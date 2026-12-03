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
transcript_sha256: 1bc24ed1694cc1006d11d75aa154c6bd7ea4dde699c14b3f3fabc3ac72162bed
timeline_sha256: 1549cb22ba17f8126995ecfb29f4dd9b1925e1cfd73e36c9ad4cd1f51eae8486
speech_guide_version: 5
doc_type: article
topic: Harbor plan
summary: A fictional harbor plan.
tags:
- harbor
enriched_by: speech-fixture
summary_points:
- id: b1
  statement: A call about the harbor
  anchors:
  - speech-s1..speech-s1
topics:
- id: t1
  title: Harbor topic
  description: A fictional chapter.
  anchors:
  - speech-s1..speech-s1
  - speech-s4..speech-s4
  - speech-s5..speech-s5
facts:
- id: k1
  kind: identity
  party: Ilse Brandt
  role: Harbor Office
  anchors:
  - speech-s1..speech-s1
- id: k2
  kind: event
  topic: t1
  statement: The call opens on 3 March
  date: 3 March
  anchors:
  - speech-s1..speech-s1
- id: k3
  kind: quantity
  topic: t1
  statement: The lead time is 45 seconds
  amount: 45 seconds
  anchors:
  - speech-s2..speech-s3
- id: k4
  kind: quantity
  topic: t1
  statement: The fee is EUR 14,200
  amount: EUR 14,200
  anchors:
  - speech-s4..speech-s4
- id: k5
  kind: requirement
  topic: t1
  statement: The crew must not leave before 18:00
  force: must not
  date: before 18:00
  anchors:
  - speech-s4..speech-s4
- id: k6
  kind: target
  topic: t1
  statement: The notes are under clause 4
  target: clause 4
  anchors:
  - speech-s5..speech-s5
- id: k7
  kind: target
  topic: t1
  statement: The notes are at a link
  target: https://example.invalid/a?b=1
  anchors:
  - speech-s5..speech-s5
dates:
- id: d1
  date: 3 March
  items:
  - k2
  anchors:
  - speech-s1..speech-s1
- id: d2
  date: before 18:00
  items:
  - k5
  anchors:
  - speech-s4..speech-s4
---

<!--mdfy-speech-guide-->

## Contents

- Harbor topic [0:00:00–0:00:04](#speech-s1) [0:03:00–0:03:04](#speech-s5) <!--mdfy-speech-t1-->

<!--mdfy-speech-guide-end-->

## Time Contents

- [0:00:00.000](#speech-s1)

## Transcript

- <a id="speech-s1"></a>[0:00:00.000](#speech-s1) Ilse Brandt from the Harbor Office opens the call on 3 March at 15&#58;00&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46;
- <a id="speech-s2"></a>[0:01:00.000](#speech-s2) The pier crew needs thirty seconds of lead time&#44; so make it 45
- <a id="speech-s3"></a>[0:01:04.000](#speech-s3) seconds&#44; not thirty&#46;
- <a id="speech-s4"></a>[0:02:00.000](#speech-s4) The fee is EUR 14&#44;200 and the crew must not leave the quay before 18&#58;00&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46;
- <a id="speech-s5"></a>[0:03:00.000](#speech-s5) See clause 4 and https&#58;&#47;&#47;example&#46;invalid&#47;a&#63;b&#61;1 for the notes&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46; Quiet tide words&#46;

<!-- mdfy-speech-timeline-v1
s1 0 4000 0 502
s2 60000 64000 503 565
s3 64000 68000 566 586
s4 120000 124000 587 1091
s5 180000 184000 1092 1585
["span",1,1,0,34]
["span",2,1,0,70]
["span",3,1,35,69]
["span",4,2,52,62]
["span",5,3,0,19]
["span",6,4,0,21]
["span",7,4,0,72]
["span",8,4,26,71]
["span",9,5,0,16]
["span",10,5,0,61]
["span",11,5,17,46]
["guide","b1",null,{"statement":[2]}]
["guide","t1",null,{"title":[2,7,10],"description":[2,7,10]}]
["guide","k1","identity",{"party":[1],"role":[1]}]
["guide","k2","event",{"statement":[3],"date":[3]}]
["guide","k3","quantity",{"statement":[4,5],"amount":[4,5]}]
["guide","k4","quantity",{"statement":[6],"amount":[6]}]
["guide","k5","requirement",{"statement":[8],"force":[8],"date":[8]}]
["guide","k6","target",{"statement":[9],"target":[9]}]
["guide","k7","target",{"statement":[11],"target":[11]}]
-->
