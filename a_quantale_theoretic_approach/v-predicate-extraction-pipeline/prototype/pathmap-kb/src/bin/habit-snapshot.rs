use pathmap::PathMap;
use pathmap::paths_serialization::{serialize_paths_with_auxdata, deserialize_paths_with_auxdata};
use pathmap::zipper::{ZipperIteration, ZipperMoving};
use std::{env, fs::{self, File}, io::{self, BufRead, BufReader, Write}, path::PathBuf};

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let args: Vec<_> = env::args().collect();
    if args.len() != 3 { return Err("usage: habit-snapshot save|load FILE".into()); }
    let path = PathBuf::from(&args[2]);
    match args[1].as_str() {
        "save" => {
            let mut map = PathMap::<u64>::new();
            for line in io::stdin().lock().lines() {
                let line = line?;
                if !(line.starts_with("O (") || line.starts_with("A (")) {
                    return Err("invalid snapshot row".into());
                }
                map.set_val_at(line.as_bytes(), 1);
            }
            if let Some(parent) = path.parent() { fs::create_dir_all(parent)?; }
            let temporary = path.with_extension("pending");
            let mut file = File::create(&temporary)?;
            file.write_all(b"habit-pathmap/1\n")?;
            serialize_paths_with_auxdata(map.read_zipper(), &mut file, |_, _, _| {})?;
            file.sync_all()?;
            fs::rename(&temporary, &path)?;
            if let Some(parent) = path.parent() { File::open(parent)?.sync_all()?; }
        }
        "load" => {
            let mut file = BufReader::new(File::open(&path)?);
            let mut header = String::new();
            file.read_line(&mut header)?;
            if header != "habit-pathmap/1\n" { return Err("unsupported snapshot version".into()); }
            let mut map = PathMap::<u64>::new();
            deserialize_paths_with_auxdata(map.write_zipper(), file, |_, _| 1)?;
            let mut zipper = map.read_zipper();
            while zipper.to_next_val() { println!("{}", std::str::from_utf8(zipper.path())?); }
        }
        _ => return Err("unknown command".into()),
    }
    Ok(())
}
