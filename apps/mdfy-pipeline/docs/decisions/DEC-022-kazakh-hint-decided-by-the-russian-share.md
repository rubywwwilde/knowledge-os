---
id: DEC-022
title: The Kazakh language hint counts ә қ ғ ұ і and is decided by how much Russian a text holds
status: accepted
date: 2026-11-23
decided_by: architect
---

## Context

[SPEC-013](../specs/SPEC-013-one-registration-per-format.md) gives a picture's page request a language code computed by code from the document's own text, on the principle "no hint rather than a wrong hint". Its `kk` row gave `kk` when the share K of the letters `ә қ ғ ұ` among Cyrillic letters was at least a fixed 4.5%, assuming about 7–9% in ordinary Kazakh, and the corpus had to hold no text with K between 3.5% and 5.5%.

The agent who wrote the corpus found natural Kazakh lower than that. To keep the band empty it withdrew its natural technical text, its loanword-heavy note and its Kazakh-with-Russian minutes, and wrote denser Kazakh in their place. The corpus therefore passed by being chosen for the rule.

The Architect measured invented Kazakh of the kinds the owner's documents hold (technical text, instruction, official letter, minutes, contract, narrative, two loanword-heavy notes) with the corpus author's definitions, together with the author's withdrawn drafts and the corpus itself: 17 Kazakh texts in all, plus 3 Kazakh texts with about a sixth Russian.

| Measure | Loanword-heavy Kazakh (4 texts) | Other Kazakh (13 texts) | Russian (9 texts of at least 300 letters) |
|---|---|---|---|
| K over `ә қ ғ ұ` | 1.5–4.8% | 5.3–9.4% | 0, or 0.3% when quoting 6 Kazakh names |
| K over `ә қ ғ ұ і` | 6.7–9.9% | 10.1–14.4% | 0, or 0.3% |
| R, share of Russian function words among words | 0 | 0 | 10.6–23.8% |

An invented Russian list of Kazakh staff names with Russian job titles measured K 6.65% over `ә қ ғ ұ` and R 8.5%.

Under the old rule 3 of the 4 loanword-heavy texts got no hint, so ordinary Kazakh business documents would lose it. Lowering the 4.5% alone cannot help: K falls with Russian in a mix just as it falls with loanwords, so any lower value gives `kk` to a document that is mostly Russian. The invented list of Kazakh staff names with Russian job titles already got `kk` under the old rule (K 6.65%), which is a wrong hint.

## Options

Criteria: no wrong code for the corpus's languages and mixes; ordinary Kazakh of every kind gets `kk`; the neighbours (Uyghur, Tatar, Bashkir, Kyrgyz, Mongolian, Uzbek, Tajik, Ukrainian, Belarusian) stay out; one table read by one function.

1. **Keep K over `ә қ ғ ұ` at 4.5% and add natural Kazakh in the band to the corpus with no expected hint.** The band rule forbids such texts, and a pure Kazakh document with no hint is the failure the hint exists to fix. It lost.
2. **Lower the fixed K share to about 1.5%.** Loanword-heavy Kazakh passes. A Russian document with a fifth of ordinary Kazakh also passes, and gets `kk` although its main language is Russian. It lost.
3. **Count `і` with `ә қ ғ ұ` for K, keep three distinct letters with `і` required among them, and decide a mix by R, the share of Russian function words, with a fixed maximum (chosen).** `і` is frequent in the Kazakh suffixes that loanwords take, so the spread of K across kinds of Kazakh falls from about six times to about two. `і` is absent from Uyghur, Tatar, Bashkir, Kyrgyz, Mongolian, Uzbek and Tajik, and it occurred 17–48 times in each of the 19 Kazakh texts measured by the time of the specification's reading. Requiring it keeps out Cyrillic Uyghur, whose `ә қ ғ` give three distinct letters and whose only letter outside Kazakh's alphabet is `җ`. An invented 455-letter Uyghur text without `җ` got `kk` without this requirement (K 11.4%, R 0), and so did the earlier rule. Ukrainian and Belarusian have it, but they have none of `ә қ ғ ұ` and carry `ї є ґ ў`, so the three-letter rule and the absent letters still keep them out. `ң ө ү һ` stay out of K because Kyrgyz, Mongolian, Tatar and Bashkir share them. R is 0 in every Kazakh text measured, loanword-heavy ones included, because Kazakh grammar words carry the loanwords. It measures the Russian part directly. The row then needs an absent-word set beside its absent letters, as the `en` row already has. It costs one word list in the table and one more measured quantity in the manifest and the module test.
4. **Add Kazakh function words as present markers.** The table allows one present set per row, so this would replace the letters that keep Kyrgyz, Tatar and Uzbek out with lists of their function words, and every neighbour would have to be measured again. It lost.

The same measurement found a wrong hint for the owner's main pair on the `ru` row. Kazakh typed with Russian look-alike letters (`к` for `қ`, `и` for `і`, `у` for `ұ ү`, and so on) contains no excluded letter. All 8 invented texts typed this way got `ru`. Kazakh function words as such typing writes them (`жане`, `ушин`, `туралы`, `кейин`, …) measured 1.3–10% of the words in those texts and 0 in every Russian text, so they become absent words of the `ru` row. Where `і` is typed as Latin `i`, three of them become `ушiн`, `кейiн` and `дейiн`. One 474-letter text then held none of the listed words and got `ru`, so these three spellings are listed too. With them, both typings of all 19 Kazakh texts measure 1.25–10%.

## Decision

Option 3. The `kk` row's present letters are `ә қ ғ ұ і`. Their share K must be at least 4.0%, at least three of them must occur with `і` among them, and R must be at most 5.0%. These values are fixed, as the 4.5% was, so tuning cannot move the decision about mixes. The `ru` row gains the absent words above, and their share may be tuned against the corpus like the row's other shares.

Measured on invented mixes: an ordinary or a loanword-heavy Kazakh text, with Russian of four kinds (a list of names, a technical text, a narrative, a text with many numbers) before or after it.
- With a tenth Russian, every mix gets `kk`.
- With 15–30% Russian, most get `kk`. The Russian text with many numbers is dense in function words. With it, the mix with ordinary Kazakh gets `kk` at 15% and none from 20%, and the mix with loanword-heavy Kazakh gets none from 15%.
- With 40% Russian prose or more, none gets `kk`.
- When the Russian is a list of names with few function words, a mix with ordinary Kazakh still gets `kk` with up to half Russian, and none at 60%. That is not a wrong code for a document that is half Kazakh.

All 17 Kazakh texts and the 3 Kazakh texts with about a sixth Russian get `kk`. Every other corpus text gets its stated result. The withdrawn Uzbek drafts and the staff list get no hint.

The corpus loses its band for natural texts: texts of one language are written for their kind and kept whatever they measure. Only constructed Russian–Kazakh mixes keep a distance from the fixed values, because their expected result near those values is a judgment, not a fact.

## Consequences

- Ordinary Kazakh documents, loanword-heavy ones included, get `kk`. A document that is half Russian prose and half Kazakh now gets no hint, where the earlier text allowed `kk`. If its Russian half is a list of names, it may still get `kk`.
- Cyrillic Uyghur gets no hint, where the earlier rule gave `kk`.
- A list of Kazakh names with Russian titles and sentences gets no hint instead of `kk`.
- The corpus author restores the withdrawn natural Kazakh texts and Uzbek texts, adds the kinds listed in SPEC-013 and records K and R in the manifest.
- Known limits, best effort outside the corpus:
  - a Russian table with no function words that is mostly Kazakh names may get `kk`;
  - a Kyrgyz or Mongolian text whose letters are about a fifth Kazakh names may get `kk`, as under the earlier rule;
  - a Kazakh text of any length typed with look-alike letters gets `ru` if it holds none of the listed words; the lowest share measured was a single word in 80;
  - Kazakh written with Latin `i` for `і` and its other letters intact gets no `kk`, because `і` is required.
- The values were measured on invented Kazakh written by an agent, not checked by a Kazakh reader. A natural Kazakh text that the rule misses, or a wrong code, is a defect report under SPEC-013's boundary of the guarantee.

## Correction before commit

2026-11-23, after the Verifier's reading of SPEC-013 (Findings 44–46). This record was not yet committed and was corrected in place:
- `і` is required among the three letters, which keeps Cyrillic Uyghur out;
- the `ru` row's absent words include the Latin-`i` spellings `ушiн`, `кейiн` and `дейiн`;
- the claim that a half-Russian document gets no hint is narrowed to Russian prose.
