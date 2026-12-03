---
{
  kind: csv, media_type: text/csv, converter: csv-rfc4180/1,
  sha256: b348a3a11cc94e2c3f8714adb7c4d93a8076ed56d597b5e3cb309247b72bae4e, size_bytes: 203, source_encoding: utf-8, csv_dialect: {delimiter: comma, sep_line: false}, csv_census: {cells: 20, columns: 5, controls_removed: 0, large_sheets: 0, long_cells: 0, quote_irregular: 0, ragged_rows: 0, rows: 4, rows_not_sent: 0, rows_omitted: 0, sheets_not_sent: 0, texts_cut: 0},
  doc_type: other,
  topic: Shipment entries,
  summary: 'For lot QF-17, 42 units were counted at receiving. The release minimum for lot QF-17 is 50 units. QF-17 has 42 units against a release minimum of 50. QF-17 is below the release minimum.',
  enriched_by: fictional.transport,
  eligible_runs: [[0, 331]],
  section_map_version: 4, evidence_version: 2, unmarked_body_sha256: f895dd2ddf4f3403f9e744e7bea943848ee99fae0752dd9a30272dacd7363430
}
---

<!--mdfy-v3-0-guide-->

## Brief

- For lot QF&#45;17&#44; 42 units were counted at receiving&#46; [§1](#mdfy-v3-0-f1) <!--mdfy-v3-0-b1-->
- The release minimum for lot QF&#45;17 is 50 units&#46; [§1](#mdfy-v3-0-f1) <!--mdfy-v3-0-b2-->
- QF&#45;17 has 42 units against a release minimum of 50&#46; QF&#45;17 is below the release minimum&#46; [§1](#mdfy-v3-0-f1) <!--mdfy-v3-0-b3-->

## Contents

- Shipment entries · For lot QF&#45;17&#44; 42 units were counted at receiving&#46; The release minimum for lot QF&#45;17 is 50 units&#46; QF&#45;17 has 42 units against a release minimum of 50&#46; QF&#45;17 is below the release minimum&#46; [§1](#mdfy-v3-0-f1) <!--mdfy-v3-0-t1-->
  - **quantity** QF&#45;17 was observed at receiving with 42 units&#46; · Amount=42 [§1](#mdfy-v3-0-f1) <!--mdfy-v3-0-k1-->
  - **quantity** The release minimum for QF&#45;17 is 50 units&#46; · Amount=50 [§1](#mdfy-v3-0-f1) <!--mdfy-v3-0-k2-->

<!--mdfy-v3-0-guide-end-->
<!--mdfy-v3-0-open-f1--><a id="mdfy-v3-0-f1"></a>
| # | A | B | C | D | E |
| --- | --- | --- | --- | --- | --- |
| 1 | Kind | Lot | Value | Unit | Note |
| 2 | Observation | QF-17 | 42 | units | Counted at<br>receiving |
| 3 | Requirement | QF-17 | 50 | units | Minimum for release. QF-17 is below the release minimum. |
| 4 | Context | QF-27 | 61 | units | Sentinel record four |


<!--mdfy-v3-0-close-f1-->
<!--mdfy-v3-0-index
["fragment",1,0,332,{"spans":[[1,105,171],[2,172,271]]}]
["guide","b1",null,{"statement":[1]}]
["guide","b2",null,{"statement":[2]}]
["guide","b3",null,{"statement":[1,2]}]
["guide","t1",null,{"title":[1,2],"description":[1,2]}]
["guide","k1","quantity",{"statement":[1],"amount":[1]}]
["guide","k2","quantity",{"statement":[2],"amount":[2]}]
mdfy-v3-0-index-end-->
