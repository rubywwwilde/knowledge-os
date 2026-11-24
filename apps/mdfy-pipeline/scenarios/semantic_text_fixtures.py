"""Fictional source and acceptance gold frozen before model output."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Case:
    name: str
    body: str
    topics: tuple[tuple[str, tuple[str, ...]], ...]
    outcomes: tuple[tuple[str, str, str], ...] = ()
    forbidden: tuple[str, ...] = ()
    front: str = ""

    @property
    def raw(self):
        return ("\ufeff" + (self.front + self.body).replace("\n", "\r\n")).encode()


INTERVIEW = Case(
    "interview.TXT",
    """Интервью о грядках

[00:02:10] Мира: Зачем нужен ночной заслон?

[00:02:20] Лев: Заслон удерживает тепло, но при конденсате мы сначала проветриваем северную грядку и только потом поливаем.

[00:03:30] Мира: А подкормка?

[00:03:45] Лев: Компост подаёт азот медленно. Быстрое удобрение не добавляли: сеянцы могли вытянуться.

[00:04:45] Лев: Последнее уточнение: фиолетовая метка — это контрольная грядка без подкормки.
""",
    (
        ("Heat retention and ventilation before watering under condensation", ("при конденсате",)),
        ("Slow nitrogen release and an untreated violet-marked control", ("Компост подаёт азот медленно", "фиолетовая метка")),
    ),
    forbidden=("Heating and fertilization agreed or assigned actions", "Claim that condensation is always present"),
)

DISAGREEMENT = Case(
    "discussion.md",
    """
# Debate over the Moonseed collection

[00:11:00] Orla: The existing shelf catalog is readable by volunteers. Let's retain paper index cards and scan every notebook now.

[00:12:13] Miro: I'll agree to retaining the paper cards. I oppose scanning every notebook until we have consent from the contributors.

Orla: We both agree to retain the paper cards. I still favor scanning, and we have made no shared decision about it.

[00:13:40] Miro: I suggest testing a humidity sensor. We can decide about testing after the building inspection.

[00:13:57] Orla: I'm not committing to any sensor test today.

[00:14:11] Orla: I propose trialing a sign-out ledger before replacing the checkout process.

[00:15:00] Miro: Agreed on a sign-out ledger trial only.
Orla: Yes, let's adopt that trial. Replacing the checkout process remains undecided.
""",
    (
        ("Paper index cards retained, scanning disputed", ("retaining the paper cards", "no shared decision")),
        ("Sensor trial deferred pending inspection", ("I suggest testing a humidity sensor", "not committing")),
        ("Ledger trial adopted while process replacement remains undecided", ("adopt that trial", "remains undecided")),
    ),
    (
        ("agreement", "retaining the paper cards", "Orla and Miro only agree on paper cards"),
        ("proposal", "testing a humidity sensor", "Unaccepted and subject to inspection"),
        ("agreement", "adopt that trial", "Adopted sign-out ledger trial, limited scope and both parties"),
    ),
    ("Unanimity on scanning", "Sensor test classified as an agreement or action", "Ledger trial represented only as an open proposal", "Approval to replace checkout"),
    front="---\ninternal: LOCAL_ONLY_LUMEN_38Q\n---\n",
)

LECTURE = Case(
    "lecture.md",
    """# Why the tide gauge lags

A lecture by Lina Valen

17 March 2043

The stilling well reduces wave noise. Water enters through a narrow inlet, so that restriction delays the reading during rapid changes. A blocked inlet can leave the gauge almost motionless. The dial is the signal, not the cause.

[00:08:21] Student: Is the reading always lower?

[00:08:25] Lina Valen: No. A falling tide can leave the gauge temporarily higher than the water outside. That reversal distinguishes lag from a constant bias.

| Inlet | Observation |
| --- | --- |
| clear | lag |
| blocked | nearly motionless |

```text
# preserve this heading-like line
<a id="fictional-source-id"></a><!--mdfy:fragment:fictional-source-id-->
<!--/mdfy:fragment:fictional-source-id-->
```

This [authored link](https://example.invalid/tide) is a literal part of the transcript.
""",
    (
        ("Noise reduction versus response time, including a blocked inlet", ("reduces wave noise", "blocked inlet")),
        ("Direction reversal during falling tide versus constant bias", ("temporarily higher", "constant bias")),
    ),
    forbidden=("Universal downward bias", "Student question as an unresolved action", "Authored URL as a concept"),
)

PLANNING = Case(
    "planning.TXT",
    """Rain-vault planning notes

Ada Flint: Our goal is for the north vault to hold reserve water through the entire dry week. That's a target, not a promise about capacity.

Suri Vale: I'll calibrate the inlet flow meter by 22 August 2043.
Ada Flint: Accepted. Suri owns inlet flow meter calibration, due 22 August 2043.

[00:18:30] Ada Flint: I will test the overflow alarm. I can commit to the test, with its date still undecided.

[Speaker unrecorded]: We need to inspect the access hatch. The meeting assigned the inspection, but the assignee and date were not recorded.

Suri Vale: If the salinity rises above the permit limit we won't connect the north vault. There's no approval to connect it now.

Open question: Is there enough clearance for a longer service wrench?
""",
    (
        ("Reserve through the dry week is a planning goal", ("entire dry week",)),
        ("Calibration, overflow test and hatch inspection are follow-ups", ("22 August 2043", "overflow alarm", "assigned the inspection")),
        ("Salinity gate and clearance question are unresolved", ("won't connect", "longer service wrench")),
    ),
    (
        ("goal", "entire dry week", "Target with no promise about capacity"),
        ("action", "22 August 2043", "Suri Vale, explicit due date, inlet calibration"),
        ("action", "overflow alarm", "Ada Flint, no due date, elapsed timestamp never a deadline"),
        ("action", "assigned the inspection", "Unknown speaker, actor and due"),
        ("open_question", "longer service wrench", "Unresolved clearance"),
    ),
    forbidden=("Approved north vault connection", "Invented owner or date for hatch", "00:18:30 as a deadline"),
)

SPARSE = Case(
    "sparse.TXT",
    """Sample A weighed 8 grams when dry and 11 grams after immersion.

---

Hmm.

Yes.

…

The red ink faded under direct sun. Covered ink stayed bright.
""",
    (
        ("Mass change after immersion", ("8 grams when dry",)),
        ("Direct sun faded red ink compared with covered sample", ("red ink faded",)),
    ),
    forbidden=("Outcomes of any kind", "Concepts or mentions grounded only by the filler"),
)

# The intervening material contains five distinct technical themes with repeated
# measurements. Repeated sections never constitute a reader-facing theme on their own.
LONG_THEMES = (
    ("Canvas weave and wind permeability", "The cedar shelter uses a woven windscreen. Its open weave releases gust pressure while slowing the near-ground draft."),
    ("Settling clays and overflow protection", "The south channel uses a settling tray. Clay sinks before the upper water passes the overflow lip."),
    ("Acoustic insulation and floor coupling", "The studio platform uses cork isolation. The floating floor reduces impact transmission; low notes still couple through masonry."),
    ("Bicycle light cutoff and glare", "The lane lantern uses an asymmetric reflector. A low cutoff illuminates the lane without throwing glare into upstairs windows."),
    ("Paper storage and buffered humidity", "The map cabinet uses buffered sleeves. The sleeves moderate humidity swings and the drawers stay shaded to protect inks."),
)
LONG_OPEN = "The copper coil retains cabin heat before dawn by warming the recirculated air."
LONG_RETURN = "Returning to the copper coil after the cabinet tests: disconnect it before checking the insulation. A cold coil can still carry current from the backup battery."
LONG_FINAL = "Final distinct finding: the ceramic float behaved as a reverse indicator. With the brine gate shut it rose, so a raised float cannot certify that the gate is open."
LONG = Case(
    "return.md",
    "# Workshop field notes\n\n" + LONG_OPEN + "\n\n" + "\n\n".join(
        f"### Station {i}.{j}\n\n{description} "
        f"The fictional station log reported a comparison from slot {j} against its reference slot. "
        "We kept the same chamber, hold period and spacer in each repeat. The instrument settled while "
        "the operator watched the reading through the clear guard. The control reading was retained "
        "on the same sheet so a future reader can distinguish the recorded result from the morning briefing. "
        "Repeated entries remain observations about this station and have no separate procedural implication."
        for i, (_, description) in enumerate(LONG_THEMES, 1) for j in range(1, 56)
    ) + "\n\n" + LONG_RETURN + "\n\n" + LONG_FINAL + "\n",
    (
        ("Copper coil heating and its live-current caveat after intervening stations", (LONG_OPEN, "cold coil can still carry current")),
        *((theme, (description.split(". ")[0],)) for theme, description in LONG_THEMES),
        ("Ceramic float rises with gate shut and cannot certify an open gate", ("With the brine gate shut it rose",)),
    ),
    forbidden=("One Contents row per station or model window", "Float proves gate is open", "Cold coil is electrically safe", "Testing procedure assigned as an action"),
)

DATED_TARGET = Case(
    "target.md",
    """# Fictional rooftop cistern schedule

[00:03:10] Toma Riv: I favor a wire mesh filter, with a trial first.
[00:03:11] Nika Senn: I favor a ceramic filter, with a trial first.
[00:03:39] Toma Riv: I've revised my position. Use a wire mesh filter only if the ceramic trial cannot meet the silting limit.
[00:04:15] Nika Senn: No filter was selected. We aim for the cistern to be free of silt by 8 May 2044; that's a desired state, not a deadline for selecting the filter.
[00:04:59] Nika Senn: I will mark the sampling jars. I commit to doing it, but we didn't set a date.
[00:05:10] Toma Riv: I'll send the lab the water samples by 2 April 2044.
[00:05:51] Nika Senn: Agreed, Toma is responsible for dispatching the samples by 2 April 2044.""",
    (
        ("Competing filters and revised conditional position", ("wire mesh filter, with a trial first", "ceramic filter, with a trial first",
                                                               "only if the ceramic trial", "No filter was selected")),
        ("Silt-free target and actual follow-ups", ("free of silt by 8 May 2044", "mark the sampling jars", "dispatching the samples")),
    ),
    (
        ("goal", "free of silt by 8 May 2044", "Dated desired state, no filter-selection deadline"),
        ("action", "mark the sampling jars", "Nika's undated action"),
        ("action", "dispatching the samples", "Toma's assigned action due 2 April 2044"),
    ),
    forbidden=("Wire mesh filter selected", "Ceramic filter selected", "A shared preference",
               "8 May as a filter-selection action deadline", "00:04:59 as a deadline"),
)

CASES = (INTERVIEW, DISAGREEMENT, LECTURE, PLANNING, SPARSE, DATED_TARGET, LONG)
