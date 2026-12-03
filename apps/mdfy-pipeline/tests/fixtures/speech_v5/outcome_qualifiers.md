---
kind: media
media_type: audio/ogg
sha256: bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb
size_bytes: 123
converter: whisper
media_kind: audio
container: ogg
audio_stream: 1
duration_ms: 7200000
speech_timeline_version: 1
transcript_sha256: 71f974ea00c0ae554760b6b768eefb08cdf32e811075b90d11f86b2eb9a3dc58
timeline_sha256: 251dbfd40c86631252239a9be3bd9ef1abc464cc79993e4d1de645fc055d9850
speech_guide_version: 5
doc_type: article
topic: Harbor plan
summary: A fictional harbor plan.
tags:
- harbor
enriched_by: speech-fixture
summary_points:
- id: b1
  statement: Plan the pier
  anchors:
  - speech-s1..speech-s1
topics:
- id: t1
  title: Harbor topic
  description: A fictional chapter.
  anchors:
  - speech-s1..speech-s1
  - speech-s4..speech-s4
outcomes:
- id: o1
  kind: action
  statement: Build the pier
  actor: harbor
  due: line 2
  modality: stated
  certainty: firm
  anchors:
  - speech-s1..speech-s1
  - speech-s2..speech-s2
  - speech-s3..speech-s3
dates:
- id: d1
  date: line 2
  items:
  - o1
  anchors:
  - speech-s1..speech-s1
  - speech-s2..speech-s2
  - speech-s3..speech-s3
---

<!--mdfy-speech-guide-->

## Contents

- Harbor topic [0:00:00–0:00:04](#speech-s1) [0:05:00–0:05:04](#speech-s4) <!--mdfy-speech-t1-->

<!--mdfy-speech-guide-end-->

## Time Contents

- [0:00:00.000](#speech-s1)
- [0:05:00.000](#speech-s4)

## Transcript

- <a id="speech-s1"></a>[0:00:00.000](#speech-s1) Fiction line 0 about the harbor&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46;
- <a id="speech-s2"></a>[0:01:40.000](#speech-s2) Fiction line 1 about the harbor&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46;
- <a id="speech-s3"></a>[0:03:20.000](#speech-s3) Fiction line 2 about the harbor&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46;
- <a id="speech-s4"></a>[0:05:00.000](#speech-s4) Fiction line 3 about the harbor&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46;

<!-- mdfy-speech-timeline-v1
s1 0 4000 0 140
s2 100000 104000 141 281
s3 200000 204000 282 422
s4 300000 304000 423 563
["span",1,1,0,32]
["span",2,2,0,32]
["span",3,3,0,32]
["span",4,4,0,32]
["guide","b1",null,{"statement":[1]}]
["guide","t1",null,{"title":[1,4],"description":[1,4]}]
["guide","o1","action",{"statement":[1],"actor":[2],"due":[3],"modality":[1],"certainty":[1]}]
-->
