//! Compact, memory-mappable dictionaries shared by every perspective shard.

use crate::shard_format::{DictionaryMetadata, file_metadata, validate_file};
use memmap2::Mmap;
use std::collections::HashMap;
use std::fs::File;
use std::io::{self, BufWriter, Write};
use std::path::Path;

pub const DICTIONARY_FORMAT_VERSION: &str = "pathmap-dictionary/1";
const MAGIC: &[u8; 8] = b"PMDICT1\0";
const HEADER_SIZE: usize = 16;
const ENTRY_SIZE: usize = 24;

/// Write a sorted `u64 -> UTF-8` dictionary as a fixed-width lookup table and string blob.
pub fn write_dictionary(
    directory: &Path,
    name: &str,
    dictionary: &HashMap<u64, String>,
) -> io::Result<DictionaryMetadata> {
    let index_file = format!("{name}.dict-index");
    let data_file = format!("{name}.dict-data");
    let mut entries: Vec<_> = dictionary.iter().collect();
    entries.sort_unstable_by_key(|(id, _)| **id);

    let mut index = BufWriter::new(File::create(directory.join(&index_file))?);
    let mut data = BufWriter::new(File::create(directory.join(&data_file))?);
    index.write_all(MAGIC)?;
    index.write_all(
        &u64::try_from(entries.len())
            .map_err(|_| invalid("dictionary entry count does not fit in u64"))?
            .to_le_bytes(),
    )?;

    let mut offset = 0u64;
    for (id, text) in entries {
        let bytes = text.as_bytes();
        let length = u64::try_from(bytes.len())
            .map_err(|_| invalid("dictionary string length does not fit in u64"))?;
        index.write_all(&id.to_le_bytes())?;
        index.write_all(&offset.to_le_bytes())?;
        index.write_all(&length.to_le_bytes())?;
        data.write_all(bytes)?;
        offset = offset
            .checked_add(length)
            .ok_or_else(|| invalid("dictionary data offset overflow"))?;
    }
    index.flush()?;
    data.flush()?;

    Ok(DictionaryMetadata {
        format_version: DICTIONARY_FORMAT_VERSION.to_owned(),
        entry_count: dictionary.len(),
        index: file_metadata(directory, &index_file)?,
        data: file_metadata(directory, &data_file)?,
    })
}

/// Read-only dictionary whose fixed-width index and string bytes remain file-backed.
pub struct MappedDictionary {
    index: Mmap,
    data: Option<Mmap>,
    entry_count: usize,
}

impl MappedDictionary {
    pub fn open(directory: &Path, metadata: &DictionaryMetadata) -> io::Result<Self> {
        if metadata.format_version != DICTIONARY_FORMAT_VERSION {
            return Err(invalid(format!(
                "unsupported dictionary format: {}",
                metadata.format_version
            )));
        }
        validate_file(directory, &metadata.index)?;
        validate_file(directory, &metadata.data)?;

        let index_file = File::open(directory.join(&metadata.index.file))?;
        // SAFETY: immutable snapshots are never modified in place and the mapping owns its file
        // pages for the full lifetime of the dictionary.
        let index = unsafe { Mmap::map(&index_file)? };
        let expected_size = metadata
            .entry_count
            .checked_mul(ENTRY_SIZE)
            .and_then(|bytes| bytes.checked_add(HEADER_SIZE))
            .ok_or_else(|| invalid("dictionary index size overflow"))?;
        if index.len() != expected_size || index.get(..8) != Some(MAGIC.as_slice()) {
            return Err(invalid("invalid dictionary index header or size"));
        }
        let encoded_count = u64::from_le_bytes(index[8..16].try_into().unwrap());
        if usize::try_from(encoded_count).ok() != Some(metadata.entry_count) {
            return Err(invalid("dictionary entry count mismatch"));
        }

        let data = if metadata.data.bytes == 0 {
            None
        } else {
            let file = File::open(directory.join(&metadata.data.file))?;
            // SAFETY: the immutable snapshot owns this mapping for the dictionary lifetime.
            Some(unsafe { Mmap::map(&file)? })
        };
        let data_len = data.as_ref().map_or(0, |mapping| mapping.len());
        let mut previous_id = None;
        let mut previous_end = 0usize;
        for position in 0..metadata.entry_count {
            let (id, offset, length) = entry(&index, position);
            if previous_id.is_some_and(|previous| id <= previous) {
                return Err(invalid("dictionary IDs are not strictly increasing"));
            }
            let offset = usize::try_from(offset)
                .map_err(|_| invalid("dictionary data offset does not fit in usize"))?;
            let length = usize::try_from(length)
                .map_err(|_| invalid("dictionary string length does not fit in usize"))?;
            let end = offset
                .checked_add(length)
                .ok_or_else(|| invalid("dictionary string range overflow"))?;
            if offset != previous_end || end > data_len {
                return Err(invalid("dictionary string range is invalid"));
            }
            let bytes = match &data {
                Some(data) => &data[offset..end],
                None => &[],
            };
            std::str::from_utf8(bytes)
                .map_err(|error| invalid(format!("dictionary string is not UTF-8: {error}")))?;
            previous_id = Some(id);
            previous_end = end;
        }
        if previous_end != data_len {
            return Err(invalid("dictionary data contains unreferenced bytes"));
        }

        Ok(Self {
            index,
            data,
            entry_count: metadata.entry_count,
        })
    }

    pub fn len(&self) -> usize {
        self.entry_count
    }

    pub fn is_empty(&self) -> bool {
        self.entry_count == 0
    }

    pub fn mapped_bytes(&self) -> usize {
        self.index.len() + self.data.as_ref().map_or(0, |data| data.len())
    }

    pub fn get(&self, id: u64) -> Option<&str> {
        let mut low = 0usize;
        let mut high = self.entry_count;
        while low < high {
            let middle = low + (high - low) / 2;
            let (candidate, offset, length) = entry(&self.index, middle);
            match candidate.cmp(&id) {
                std::cmp::Ordering::Less => low = middle + 1,
                std::cmp::Ordering::Greater => high = middle,
                std::cmp::Ordering::Equal => {
                    let offset = usize::try_from(offset).expect("validated dictionary offset");
                    let length = usize::try_from(length).expect("validated dictionary length");
                    let bytes = match &self.data {
                        Some(data) => &data[offset..offset + length],
                        None if length == 0 => &[],
                        None => unreachable!("validated dictionary data"),
                    };
                    return Some(std::str::from_utf8(bytes).expect("validated dictionary UTF-8"));
                }
            }
        }
        None
    }
}

fn entry(index: &[u8], position: usize) -> (u64, u64, u64) {
    let start = HEADER_SIZE + position * ENTRY_SIZE;
    (
        u64::from_le_bytes(index[start..start + 8].try_into().unwrap()),
        u64::from_le_bytes(index[start + 8..start + 16].try_into().unwrap()),
        u64::from_le_bytes(index[start + 16..start + 24].try_into().unwrap()),
    )
}

fn invalid(message: impl Into<String>) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, message.into())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;
    use std::fs::OpenOptions;
    use std::io::{Seek, SeekFrom};
    use std::time::{SystemTime, UNIX_EPOCH};

    fn temporary_directory() -> std::path::PathBuf {
        let nonce = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        std::env::temp_dir().join(format!("pathmap-dictionary-{nonce}"))
    }

    #[test]
    fn round_trip_sorted_mapped_dictionary() {
        let root = temporary_directory();
        fs::create_dir_all(&root).unwrap();
        let values = HashMap::from([
            (9, "nine".to_owned()),
            (1, "one".to_owned()),
            (5, "five λ".to_owned()),
        ]);
        let metadata = write_dictionary(&root, "symbols", &values).unwrap();
        let mapped = MappedDictionary::open(&root, &metadata).unwrap();
        assert_eq!(mapped.len(), 3);
        assert_eq!(mapped.get(1), Some("one"));
        assert_eq!(mapped.get(5), Some("five λ"));
        assert_eq!(mapped.get(7), None);
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn empty_dictionary_is_supported() {
        let root = temporary_directory();
        fs::create_dir_all(&root).unwrap();
        let metadata = write_dictionary(&root, "payloads", &HashMap::new()).unwrap();
        let mapped = MappedDictionary::open(&root, &metadata).unwrap();
        assert!(mapped.is_empty());
        assert_eq!(mapped.get(1), None);
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn rejects_structurally_invalid_index_with_valid_checksum() {
        let root = temporary_directory();
        fs::create_dir_all(&root).unwrap();
        let values = HashMap::from([(1, "one".to_owned()), (2, "two".to_owned())]);
        let mut metadata = write_dictionary(&root, "symbols", &values).unwrap();
        let path = root.join(&metadata.index.file);
        let mut file = OpenOptions::new().write(true).open(&path).unwrap();
        file.seek(SeekFrom::Start(HEADER_SIZE as u64 + 8)).unwrap();
        file.write_all(&1u64.to_le_bytes()).unwrap();
        file.flush().unwrap();
        metadata.index = file_metadata(&root, &metadata.index.file).unwrap();
        let error = MappedDictionary::open(&root, &metadata)
            .err()
            .expect("invalid offsets must be rejected");
        assert!(error.to_string().contains("string range"));
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn rejects_invalid_utf8_with_valid_checksum() {
        let root = temporary_directory();
        fs::create_dir_all(&root).unwrap();
        let values = HashMap::from([(1, "one".to_owned())]);
        let mut metadata = write_dictionary(&root, "payloads", &values).unwrap();
        fs::write(root.join(&metadata.data.file), [0xff, 0xff, 0xff]).unwrap();
        metadata.data = file_metadata(&root, &metadata.data.file).unwrap();
        let error = MappedDictionary::open(&root, &metadata)
            .err()
            .expect("invalid UTF-8 must be rejected");
        assert!(error.to_string().contains("not UTF-8"));
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn large_dictionary_keeps_values_in_mapped_files() {
        let root = temporary_directory();
        fs::create_dir_all(&root).unwrap();
        let values: HashMap<_, _> = (0..100_000u64)
            .map(|id| (id * 2 + 1, format!("symbol_{id:06}_with_payload_text")))
            .collect();
        let metadata = write_dictionary(&root, "symbols", &values).unwrap();
        let expected_bytes = usize::try_from(metadata.index.bytes + metadata.data.bytes).unwrap();
        drop(values);

        let mapped = MappedDictionary::open(&root, &metadata).unwrap();
        assert_eq!(mapped.len(), 100_000);
        assert_eq!(mapped.mapped_bytes(), expected_bytes);
        assert_eq!(mapped.get(1), Some("symbol_000000_with_payload_text"));
        assert_eq!(mapped.get(199_999), Some("symbol_099999_with_payload_text"));
        assert_eq!(mapped.get(2), None);
        assert!(std::mem::size_of_val(&mapped) < 128);
        fs::remove_dir_all(root).unwrap();
    }
}
