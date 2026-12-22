use perspective_pathmap_prototype::{BuildStats, ImmutableShardStore, Index, ResultRow, stable_id};
use std::env;
use std::fs::{self, OpenOptions};
use std::io::{self, Write};
use std::path::{Path, PathBuf};
use std::time::Instant;

fn usage() -> ! {
    eprintln!(
        "usage:\n  perspective-pathmap-prototype build --property-kb FILE --algebraic-kb FILE --out DIR [--limit-per-kind N]\n  perspective-pathmap-prototype build-jsonl --input FILE --out DIR\n  perspective-pathmap-prototype benchmark --index DIR --perspective P --concept C [--iterations N] [--extensions N]\n  perspective-pathmap-prototype properties --index DIR --perspective P --concept C\n  perspective-pathmap-prototype worlds --index DIR --perspective P --concept C --property NAME\n  perspective-pathmap-prototype property-name --index DIR --perspective P --property NAME\n  perspective-pathmap-prototype algebra --index DIR --perspective P --concept C --family sort|operation|predicate|axiom\n  perspective-pathmap-prototype perspective-relations --index DIR --perspective P --family definition|subperspective|match"
    );
    std::process::exit(2)
}

fn option(args: &[String], name: &str) -> Option<String> {
    args.iter()
        .position(|a| a == name)
        .and_then(|i| args.get(i + 1))
        .cloned()
}

fn required(args: &[String], name: &str) -> String {
    option(args, name).unwrap_or_else(|| usage())
}

fn print_rows(rows: Vec<ResultRow>) {
    for row in rows {
        println!(
            "concept={}\tfamily={}\tfeature={}\tworld={}\tevaluation_perspective={}\tstrength={:.3}\tconfidence={:.3}\tpayload={}\tevidence={}\torigin={}\tprovenance={}",
            row.concept,
            row.family,
            row.feature,
            row.world.as_deref().unwrap_or("-"),
            row.evaluation_perspective.as_deref().unwrap_or("-"),
            row.strength,
            row.confidence,
            row.payload.as_deref().unwrap_or("-"),
            row.evidence,
            row.origin.unwrap_or("-"),
            row.provenance.as_deref().unwrap_or("-")
        );
        if let (Some(strength), Some(confidence)) = (row.payload_strength, row.payload_confidence) {
            println!(
                "  payload-tv=({strength:.3}, {confidence:.3})\tpayload-evidence={}",
                row.payload_evidence.as_deref().unwrap_or("-")
            );
        }
    }
}

fn peak_rss_kib() -> Option<u64> {
    let mut usage = std::mem::MaybeUninit::<libc::rusage>::uninit();
    if unsafe { libc::getrusage(libc::RUSAGE_SELF, usage.as_mut_ptr()) } == 0 {
        let peak = unsafe { usage.assume_init() }.ru_maxrss;
        if peak > 0 {
            return Some(peak as u64);
        }
    }
    let status = fs::read_to_string("/proc/self/status").ok()?;
    status
        .lines()
        .filter_map(|line| {
            let value = line
                .strip_prefix("VmHWM:")
                .or_else(|| line.strip_prefix("VmRSS:"))?
                .trim();
            value
                .strip_suffix(" kB")
                .unwrap_or(value)
                .trim()
                .parse()
                .ok()
        })
        .max()
}

fn main() -> io::Result<()> {
    let args: Vec<String> = env::args().collect();
    let Some(command) = args.get(1).map(String::as_str) else {
        usage()
    };
    if command == "build" {
        let build_start = Instant::now();
        let mut index = Index::default();
        let mut stats = BuildStats::default();
        let limit =
            option(&args, "--limit-per-kind").map(|v| v.parse::<u64>().unwrap_or_else(|_| usage()));
        index.ingest_file(
            Path::new(&required(&args, "--property-kb")),
            true,
            limit,
            &mut stats,
        )?;
        index.ingest_file(
            Path::new(&required(&args, "--algebraic-kb")),
            false,
            limit,
            &mut stats,
        )?;
        let out = PathBuf::from(required(&args, "--out"));
        index.save(&out, stats)?;
        let build_elapsed_ms = build_start.elapsed().as_secs_f64() * 1000.0;
        let peak_rss = peak_rss_kib().unwrap_or(0);
        let mut summary = OpenOptions::new()
            .append(true)
            .open(out.join("build-stats.txt"))?;
        writeln!(summary, "build_elapsed_ms={build_elapsed_ms:.3}")?;
        writeln!(summary, "peak_rss_kib={peak_rss}")?;
        eprintln!(
            "built {} perspective shards at {}: {:?}; build_elapsed_ms={build_elapsed_ms:.3} peak_rss_kib={peak_rss}",
            index.shards.len(),
            out.display(),
            stats
        );
        return Ok(());
    }
    if command == "build-jsonl" {
        let build_start = Instant::now();
        let mut index = Index::default();
        let mut stats = BuildStats::default();
        let input = PathBuf::from(required(&args, "--input"));
        let records = index.ingest_canonical_jsonl(&input, &mut stats)?;
        let out = PathBuf::from(required(&args, "--out"));
        index.save(&out, stats)?;
        let build_elapsed_ms = build_start.elapsed().as_secs_f64() * 1000.0;
        let peak_rss = peak_rss_kib().unwrap_or(0);
        let mut summary = OpenOptions::new()
            .append(true)
            .open(out.join("build-stats.txt"))?;
        writeln!(summary, "canonical_records={records}")?;
        writeln!(summary, "build_elapsed_ms={build_elapsed_ms:.3}")?;
        writeln!(summary, "peak_rss_kib={peak_rss}")?;
        eprintln!(
            "compiled {records} canonical records into {} perspective shards at {}; build_elapsed_ms={build_elapsed_ms:.3} peak_rss_kib={peak_rss}",
            index.shards.len(),
            out.display(),
        );
        return Ok(());
    }

    let root = PathBuf::from(required(&args, "--index"));
    let perspective = required(&args, "--perspective");
    if command == "benchmark" {
        let concept = required(&args, "--concept");
        let iterations = option(&args, "--iterations")
            .map(|value| value.parse::<u64>().unwrap_or_else(|_| usage()))
            .unwrap_or(20);
        let extensions = option(&args, "--extensions")
            .map(|value| value.parse::<u64>().unwrap_or_else(|_| usage()))
            .unwrap_or(10_000);
        if iterations == 0 {
            usage();
        }
        if extensions == 0 {
            let load_start = Instant::now();
            let store = ImmutableShardStore::open(&root)?;
            let shard = store.load(&perspective)?;
            let index = shard
                .lock()
                .map_err(|_| io::Error::other("mapped shard lock is poisoned"))?;
            let load_time = load_start.elapsed();
            let warm_rows = index.build_specification(&concept)?;
            let row_count = warm_rows.len();
            let query_start = Instant::now();
            let mut checksum = 0u64;
            for _ in 0..iterations {
                let rows = index.build_specification(&concept)?;
                assert_eq!(rows.len(), row_count, "unstable specification result count");
                for row in rows {
                    checksum = checksum.wrapping_add(
                        stable_id(&row.feature).rotate_left((row.family.len() % 64) as u32),
                    );
                    if let Some(world) = row.world {
                        checksum = checksum.wrapping_add(stable_id(&world));
                    }
                }
            }
            let query_time = query_start.elapsed();
            println!(
                "backend=pathmap-mmap load_ms={:.3} rows={} iterations={} query_total_ms={:.3} query_mean_us={:.3} checksum={} extension_count=0 extension_ms=0.000 extension_query_us=0.000 peak_rss_kib={}",
                load_time.as_secs_f64() * 1000.0,
                row_count,
                iterations,
                query_time.as_secs_f64() * 1000.0,
                query_time.as_secs_f64() * 1_000_000.0 / iterations as f64,
                checksum,
                peak_rss_kib().unwrap_or(0),
            );
            return Ok(());
        }

        // The extension benchmark intentionally uses the mutable in-memory reference index.
        let load_start = Instant::now();
        let mut index = Index::load_shard(&root, &perspective)?;
        let load_time = load_start.elapsed();
        let warm_rows = index.build_specification(&perspective, &concept);
        let row_count = warm_rows.len();
        let query_start = Instant::now();
        let mut checksum = 0u64;
        for _ in 0..iterations {
            let rows = index.build_specification(&perspective, &concept);
            assert_eq!(rows.len(), row_count, "unstable specification result count");
            for row in rows {
                checksum = checksum.wrapping_add(
                    stable_id(&row.feature).rotate_left((row.family.len() % 64) as u32),
                );
                if let Some(world) = row.world {
                    checksum = checksum.wrapping_add(stable_id(&world));
                }
            }
        }
        let query_time = query_start.elapsed();
        let extension_start = Instant::now();
        index.extend_with_sorts("functional_use", "extension_concept", extensions)?;
        let extension_time = extension_start.elapsed();
        let extension_query_start = Instant::now();
        let visible_extensions = index
            .query_algebra("functional_use", "extension_concept", "sort")
            .len();
        let extension_query_time = extension_query_start.elapsed();
        assert_eq!(visible_extensions as u64, extensions);
        println!(
            "backend=pathmap load_ms={:.3} rows={} iterations={} query_total_ms={:.3} query_mean_us={:.3} checksum={} extension_count={} extension_ms={:.3} extension_query_us={:.3} peak_rss_kib={}",
            load_time.as_secs_f64() * 1000.0,
            row_count,
            iterations,
            query_time.as_secs_f64() * 1000.0,
            query_time.as_secs_f64() * 1_000_000.0 / iterations as f64,
            checksum,
            extensions,
            extension_time.as_secs_f64() * 1000.0,
            extension_query_time.as_secs_f64() * 1_000_000.0,
            peak_rss_kib().unwrap_or(0),
        );
        return Ok(());
    }

    let store = ImmutableShardStore::open(&root)?;
    let shard = store.load(&perspective)?;
    let index = shard
        .lock()
        .map_err(|_| io::Error::other("mapped shard lock is poisoned"))?;
    let rows = match command {
        "properties" => index.query_properties(&perspective, &required(&args, "--concept"))?,
        "worlds" => index.query_worlds(
            &perspective,
            &required(&args, "--concept"),
            &required(&args, "--property"),
        )?,
        "property-name" => index.query_property_name(&required(&args, "--property"))?,
        "algebra" => {
            index.query_algebra(&required(&args, "--concept"), &required(&args, "--family"))?
        }
        "perspective-relations" => {
            index.query_perspective_relations(&required(&args, "--family"))?
        }
        _ => usage(),
    };
    print_rows(rows);
    Ok(())
}
