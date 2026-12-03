---
kind: pdf
media_type: application/pdf
sha256: 74994f7b2af1cb8873dccc823758a2d35f1c0e49849a0f50cf5b43a6bf384459
size_bytes: 1643
converter: pdfium
doc_type: article
topic: Harbour works
summary: A fictional agreement.
tags:
- harbour
enriched_by: text-fixture
facts:
- id: k1
  kind: identity
  source: credit
  title:
    value: Harbour Works Agreement
    evidence:
      quote: Harbour Works Agreement
      start_byte: 0
      end_byte: 23
      page: 1
      source: native
  anchors:
  - mdfy-smap-0-1
- id: k2
  kind: identity
  source: credit
  author:
    value: Wen Okafor
    evidence:
      quote: By Wen Okafor
      start_byte: 24
      end_byte: 37
      page: 1
      source: native
  anchors:
  - mdfy-smap-0-1
- id: k3
  kind: identity
  source: credit
  date:
    value: 14 January 2027
    evidence:
      quote: 'Date: 14 January 2027'
      start_byte: 38
      end_byte: 59
      page: 1
      source: native
  anchors:
  - mdfy-smap-0-1
- id: k4
  kind: identity
  source: fact
  topic: mdfy-smap-0-1
  evidence:
  - quote: 'Supplier: Kestrel Shelving Ltd'
    start_byte: 60
    end_byte: 90
    page: 1
    source: native
  party:
    value: Kestrel Shelving Ltd
    evidence:
    - quote: 'Supplier: Kestrel Shelving Ltd'
      start_byte: 60
      end_byte: 90
      page: 1
      source: native
  role:
    value: Supplier
    evidence:
    - quote: 'Supplier: Kestrel Shelving Ltd'
      start_byte: 60
      end_byte: 90
      page: 1
      source: native
  anchors:
  - mdfy-smap-0-1
- id: k5
  kind: requirement
  source: fact
  topic: mdfy-smap-0-1
  statement: The Client gives access
  evidence:
  - quote: The Client shall give access by 1 March 2027.
    start_byte: 91
    end_byte: 136
    page: 1
    source: native
  force:
    value: shall
    evidence:
    - quote: The Client shall give access by 1 March 2027.
      start_byte: 91
      end_byte: 136
      page: 1
      source: native
  date:
    value: by 1 March 2027
    evidence:
    - quote: The Client shall give access by 1 March 2027.
      start_byte: 91
      end_byte: 136
      page: 1
      source: native
  anchors:
  - mdfy-smap-0-1
- id: k6
  kind: quantity
  source: fact
  topic: mdfy-smap-0-1
  statement: The fee
  evidence:
  - quote: The fee is EUR 14,200.50.
    start_byte: 137
    end_byte: 162
    page: 1
    source: native
  amount:
    value: EUR 14,200.50
    evidence:
    - quote: The fee is EUR 14,200.50.
      start_byte: 137
      end_byte: 162
      page: 1
      source: native
  anchors:
  - mdfy-smap-0-1
- id: k7
  kind: quantity
  source: fact
  topic: mdfy-smap-0-1
  statement: The request limit
  evidence:
  - quote: 'Limit: 500 requests per minute.'
    start_byte: 163
    end_byte: 194
    page: 1
    source: native
  amount:
    value: 500 requests per minute
    evidence:
    - quote: 'Limit: 500 requests per minute.'
      start_byte: 163
      end_byte: 194
      page: 1
      source: native
  anchors:
  - mdfy-smap-0-1
dates:
- id: d1
  date: 14 January 2027
  items:
  - k3
  anchors:
  - mdfy-smap-0-1
- id: d2
  date: by 1 March 2027
  items:
  - k5
  anchors:
  - mdfy-smap-0-1
evidence_version: 1
document_credits:
  title:
    value: Harbour Works Agreement
    section_id: mdfy-smap-0-1
    evidence:
      quote: Harbour Works Agreement
      start_byte: 0
      end_byte: 23
      page: 1
      source: native
  date:
    value: 14 January 2027
    section_id: mdfy-smap-0-1
    evidence:
      quote: 'Date: 14 January 2027'
      start_byte: 38
      end_byte: 59
      page: 1
      source: native
  authors:
  - value: Wen Okafor
    section_id: mdfy-smap-0-1
    evidence:
      quote: By Wen Okafor
      start_byte: 24
      end_byte: 37
      page: 1
      source: native
section_map_version: 1
fact_version: 2
section_toc:
  mdfy-smap-0-1:
    anchor: '#mdfy-smap-0-1'
    title: The agreement
    summary: A fictional agreement.
    keywords:
    - Agreement
    claims: []
    start_byte: 0
    end_byte: 195
    first_page: 1
    last_page: 1
    eligible_bytes: 194
    local_bytes: 1
---

<!--mdfy:toc:mdfy-smap-0--->

## Contents

1. [The agreement](#mdfy-smap-0-1)

<!--/mdfy:toc:mdfy-smap-0--->



<a id="mdfy-smap-0-1"></a><!--mdfy:section:mdfy-smap-0-1-->

Harbour Works Agreement
By Wen Okafor
Date: 14 January 2027
Supplier: Kestrel Shelving Ltd
The Client shall give access by 1 March 2027.
The fee is EUR 14,200.50.
Limit: 500 requests per minute.


<!--/mdfy:section:mdfy-smap-0-1-->

