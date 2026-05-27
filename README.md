# MangaMerge Feature Log

## v5.5 - Current

### Core Features

| # | Feature | Description |
|---|---|---|
| 1 | **Multi-format merging** | Merge any mix of .cbz, .epub, .pdf chapters into a single output file |
| 2 | **Multi-format output** | Output as .cbz, .epub, or .pdf regardless of input formats |
| 3 | **Mixed format books** | A single book can contain ch1.cbz + ch2.epub + ch3.pdf and they merge correctly |
| 4 | **Multi-threaded** | Configurable thread count, parallel processing per-book |
| 5 | **Chapter order guarantee** | Three-level sorting ensures chapters always appear in correct numerical order |
| 6 | **Natural sort** | "ch2" sorts before "ch10" (not lexicographic) |
| 7 | **Deep folder scanning** | Recursive scan through any folder depth: `root/random/bookname/chapterXX.ext` |
| 8 | **Flat folder scanning** | Non-recursive scan for simple folder structures |
| 9 | **Flask web dashboard** | Browser-based UI with dark theme, pill components, JetBrains Mono font |
| 10 | **CLI mode** | Full command-line merge without any GUI |
| 11 | **Dry run** | Preview what would happen without writing any files |

### Chapter Detection

| # | Pattern | Examples |
|---|---|---|
| 12 | `Chapter N` | Chapter 003.cbz, Chapter_12.epub, chapter 5.pdf |
| 13 | `Chap N` | Chap 5.cbz, chap03.pdf, Chap_12.epub |
| 14 | `Ch N` | Ch.7.cbz, ch_003.epub, Ch 12.pdf |
| 15 | `Vol X Ch N` | Vol 1 Ch 5.cbz, Volume2_Chapter10.epub |
| 16 | `Episode N` | ep 3.cbz, Episode_12.epub, episode5.pdf |
| 17 | `Part N` | Part 3.cbz, part_03.pdf, Pt 7.epub |
| 18 | `#N / No. N` | #5.cbz, No. 12.pdf, No3.epub |
| 19 | `Issue N` | Issue 3.cbz, issue_12.pdf |
| 20 | `Padded numbers` | 003.cbz, 0012.epub, 42.pdf |
| 21 | `Bare numbers` | 3.cbz, 12.epub |
| 22 | `Trailing numbers` | MyManga003.cbz, title_12.epub |
| 23 | **Mixed conventions** | Chap 1.cbz + Chapter 2.epub + ch3.pdf all detected correctly |
| 24 | **Decimal chapters** | Chapter 3.5.cbz detected as 3.5 |

### Split Modes

| # | Mode | Description |
|---|---|---|
| 25 | **Count** | Split into exactly N output files |
| 26 | **Chapters per volume** | Fixed number of chapters per output file |
| 27 | **Size limit** | Maximum megabytes per output file |

### Naming

| # | Feature | Description |
|---|---|---|
| 28 | **Customizable format** | Template string with placeholders |
| 29 | **6 presets** | Common naming conventions pre-built |
| 30 | `{bookname}` | Name of the book folder |
| 31 | `{start}` / `{end}` | First/last chapter number in volume |
| 32 | `{start_pad}` / `{end_pad}` | Zero-padded to 3 digits (001) |
| 33 | `{start_pad4}` / `{end_pad4}` | Zero-padded to 4 digits (0001) |
| 34 | `{vol}` / `{vol_pad}` | Volume number / zero-padded |
| 35 | `{count}` | Number of chapters in volume |
| 36 | `{total_vols}` | Total number of output volumes |
| 37 | **Subfolder creation** | Format can include `/` to create nested output folders |

### Metadata Editor

| # | Feature | Description |
|---|---|---|
| 38 | **Open Library search** | Free API, no key needed, search by title/author |
| 39 | **Trending books** | Browse daily trending books |
| 40 | **Description fetch** | Pull full book description from works endpoint |
| 41 | **Cover art download** | High-resolution cover images from Open Library |
| 42 | **Cover injection** | Embed cover as first page in CBZ or EPUB |
| 43 | **ComicInfo.xml** | Full ComicRack-standard metadata for CBZ files |
| 44 | **Dublin Core** | Standard EPUB metadata (title, creator, publisher, date, subject) |
| 45 | **Manual editing** | Edit all metadata fields directly in the UI |
| 46 | **Read existing** | Read current metadata from any CBZ or EPUB file |
| 47 | **File rename** | Optionally rename the file to match the book title |

### Batch Metadata

| # | Feature | Description |
|---|---|---|
| 48 | **Batch apply** | Apply one book's metadata to an entire folder of files |
| 49 | **Auto-match** | Each file searched by its filename automatically |
| 50 | **Batch cover** | Download and inject covers for every file |
| 51 | **Batch rename** | Rename all files to matched book titles |

### Missing Chapter Detection

| # | Feature | Description |
|---|---|---|
| 52 | **Gap detection** | Finds missing chapter numbers in sequential ranges |
| 53 | **Gap grouping** | Consecutive missing numbers grouped into ranges (e.g., "4-9") |
| 54 | **Completion percentage** | Shows how complete each book is (found/expected) |
| 55 | **Progress bars** | Color-coded: green (90%+), yellow (70%+), red (<70%) |
| 56 | **Red badge** | Missing tab shows count of books with gaps on the nav button |
| 57 | **Assume start at 1** | Toggle whether chapter 1 is expected |
| 58 | **Auto-refresh** | Re-analyzes when books are added/removed |
| 59 | **Sorted by severity** | Books with most missing chapters appear first |
| 60 | **CLI check** | `--check-missing /path` prints full report to terminal |

### File Operations

| # | Feature | Description |
|---|---|---|
| 61 | **Delete source** | Permanently remove originals after successful merge |
| 62 | **Backup before delete** | Copy source files to `_backups/` folder before deletion |
| 63 | **Skip existing** | Don't overwrite output files that already exist |
| 64 | **Verify output** | Check that output files are not empty after creation |
| 65 | **Verbose logging** | Toggle per-file logging for each chapter added |

### Format Conversion Matrix

| # | Conversion | Method |
|---|---|---|
| 66 | CBZ -> CBZ | Direct image copy |
| 67 | CBZ -> EPUB | Images wrapped in XHTML pages with TOC |
| 68 | CBZ -> PDF | Images converted to PDF pages via Pillow |
| 69 | EPUB -> CBZ | Extract images from EPUB |
| 70 | EPUB -> EPUB | Preserve HTML structure, assets, styles |
| 71 | EPUB -> PDF | Extract images, convert to PDF |
| 72 | PDF -> CBZ | Extract embedded images |
| 73 | PDF -> EPUB | Extract images, create EPUB pages |
| 74 | PDF -> PDF | Direct PdfMerger append |
| 75 | **Text EPUB fallback** | EPUBs without images include HTML content in CBZ |

### Web Dashboard UI

| # | Feature | Description |
|---|---|---|
| 76 | **Dark theme** | #0d0d0d background, minimal borders |
| 77 | **JetBrains Mono** | Monospace font for all data and labels |
| 78 | **Inter** | Sans-serif font for body text |
| 79 | **Pill components** | Rounded pill-shaped tags, buttons, status indicators |
| 80 | **Dot indicators** | 6px colored circles for pass/fail status |
| 81 | **Stat boxes** | Large number displays for books/chapters/size/results |
| 82 | **Format tags** | Color-coded .cbz (blue), .epub (green), .pdf (yellow) tags |
| 83 | **Gap chips** | Red pill-shaped indicators showing missing chapter ranges |
| 84 | **Toast notifications** | Non-intrusive feedback messages in bottom-right |
| 85 | **Progress bars** | Animated progress for merge and batch operations |
| 86 | **Auto-refresh** | State polls every 3 seconds, log refreshes every 2 seconds |
| 87 | **Responsive** | 2-column grid collapses to single column on mobile |
| 88 | **7 tabs** | Merge, Missing, Metadata, Batch, History, Settings, Log |
| 89 | **No gradients** | Flat solid backgrounds only |
| 90 | **1px borders** | Minimal border styling throughout |

### Persistence

| # | Feature | Description |
|---|---|---|
| 91 | **Config auto-save** | Settings saved to `~/.mangamerge.json` |
| 92 | **Merge history** | Last 200 merges saved to `~/.mangamerge_history.json` |
| 93 | **Profiles** | Named setting profiles in `~/.mangamerge_profiles/` |
| 94 | **Profile save/load/delete** | Full CRUD for profiles via UI |

### Logging

| # | Feature | Description |
|---|---|---|
| 95 | **Color-coded log** | Green for OK, red for errors, yellow for warnings, purple for metadata |
| 96 | **Chapter order display** | Log shows exact chapter sequence before merging |
| 97 | **Per-volume breakdown** | Each volume logs its chapter range and format mix |
| 98 | **Copy log** | Copy entire log to clipboard |
| 99 | **Clear log** | Wipe log contents |
| 100 | **Mixed format indicator** | `[MIXED]` label when a book contains multiple formats |

### Safety

| # | Feature | Description |
|---|---|---|
| 101 | **Non-destructive default** | Delete source is off by default |
| 102 | **Backup option** | Copy originals before deletion |
| 103 | **Dry run** | Preview without writing |
| 104 | **Skip existing** | Never overwrite without opt-in |
| 105 | **Verify output** | Check for empty/corrupt output files |
| 106 | **Cancel** | Stop a running merge mid-operation |
| 107 | **Permission handling** | Graceful skip on folders with access denied |

### CLI

| # | Command | Description |
|---|---|---|
| 108 | `--merge /path` | Scan and merge all books in path |
| 109 | `--out /output` | Set output directory |
| 110 | `--fmt .cbz` | Set output format |
| 111 | `--split 3` | Number of output files per book |
| 112 | `--threads 4` | Thread count |
| 113 | `--dry` | Dry run mode |
| 114 | `--check-missing /path` | Print missing chapter report |
| 115 | `--debug` | Enable debug logging |
| 116 | `--port 5555` | Web dashboard port |
| 117 | `--host 0.0.0.0` | Web dashboard host |

### Dependencies

| Library | Required | Used For |
|---|---|---|
| **Flask** | For web UI | Web dashboard |
| **Pillow** | For image conversion | CBZ/EPUB -> PDF, image processing |
| **ebooklib** | For EPUB I/O | EPUB reading, writing, metadata |
| **PyPDF2/pypdf** | For PDF I/O | PDF merging, image extraction |

All dependencies are optional. The tool works with whatever is installed and logs what's missing.

### Version History

| Version | Key Changes |
|---|---|
| v1.0 | Basic CBZ merger with Tkinter GUI |
| v2.0 | Dark theme, profiles, delete source, dry run, tree operations |
| v3.0 | Simplified single-window layout, sort/filter, move up/down |
| v4.0 | Metadata editor, Open Library API, cover injection, batch metadata |
| v5.0 | Flask web dashboard, CLI mode, history, profiles |
| v5.1 | Fixed tab switching, preset injection, API error handling |
| v5.2 | Fixed folder scanning, request parsing, name collisions |
| v5.3 | Mixed format support, shared image extractors, format conversion matrix |
| v5.4 | Missing chapter detection tab with gap analysis and badges |
| v5.5 | **Fixed chapter ordering**, natural sort, position-indexed filenames, order verification logging |
