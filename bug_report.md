# Bug Report

Findings from 10 test calls to the Pretty Good AI / Athena phone agent
(PivotPoint Orthopedics test line). Calls covered: simple scheduling, hours
& location, refill requests, insurance questions, cancellation,
rescheduling, an invalid-day booking attempt, multi-intent requests, an
intentional mid-sentence interruption, a frustrated/repeat caller, and an
ambiguous "wrong number" opener. Transcripts and recordings for all calls
are in `transcripts/` and `recordings/`.

---

### Bug 1: Agent promises a transfer to a human representative, then immediately hangs up
**Severity:** High
**Calls:** Reproduced in 8 of 10 calls — see `refill_request_1781939306.txt`,
`hours_location_1781939096.txt`, `insurance_question_1781939420.txt`,
`interruption_barge_in_1781940194.txt`, `cancel_1781940445.txt`, `multiple_requests_1781940608.txt`
call, `frustrated_repeat_caller_1781940763.txt`, and `off_topic_confused_1781940956.txt`.
**Details:** Any time a request goes beyond fresh appointment scheduling
(refills, cancellations, rescheduling, insurance questions, general
follow-ups), the agent eventually says something like "I'll connect you to
our clinic support team. Please stay on the line. Connecting you to a
representative. Please wait." A few seconds later, instead of an actual
transfer, the call plays a generic closing line — "Hello. You've reached
the Pretty Good AI test line. Goodbye." — and ends. No transfer happens, no
callback number is collected, and the caller's original request is never
resolved. This is the single most common failure across all calls and
effectively blocks every intent except basic new-appointment booking.

---

### Bug 2: Date of birth is misheard/corrupted, sometimes repeatedly in the same call
**Severity:** High
**Calls:** `interruption_barge_in_1781940194.txt` (around 00:20:05 in
server logs / mid-call) and `multiple_requests_1781940608.txt` (00:28:42–00:29:38)
**Details:** In one call, the patient stated "March 15th, 1985" twice; the
agent echoed back "03/15/2009." In another call, the patient stated "March
15th, 1978," and the agent echoed back "03/15/1950," then after a
correction, "03/15/1930" — moving further from the correct year rather
than closer — before finally getting it right on a third attempt, only
after the caller spelled out the digits ("7-8, not 30"). Getting a
patient's date of birth wrong in a medical context is a serious accuracy
issue, especially since it took multiple corrections to resolve.

---

### Bug 3: Agent repeats entire sentences verbatim within a single turn
**Severity:** Medium
**Calls:** `cancel_1781940445.txt` (00:26:52), `multiple_requests_1781940608.txt`
(00:28:31, 00:28:51), `off_topic_confused_1781940956.txt` (00:35:17)
**Details:** On several calls, the agent's response contains the same
sentence duplicated back-to-back in one turn, e.g.: "I can connect you to
our patient support team. However, I'm a pretty good AI and can do many of
the things an operator can. You want to give me a try? I can connect you to
our patient support team. However, I'm a pretty good AI and can do many of
the things an operator can. You want to give me a try?" Similarly, "Please
provide your date of birth. Please provide your date of birth." This looks
like a generation or playback bug causing duplicate output, distinct from
normal repetition for clarification.

---

### Bug 4: Agent enters an unexplained error state with no recovery path
**Severity:** Medium
**Calls:** `off_topic_confused_1781940956.txt` (00:34:30–00:34:58)
**Details:** After being asked about a prescription refill, the agent
responded "Something's not right" three times in a row, with no
explanation of what was wrong, no alternative offered, and no acknowledgment
of the caller's repeated attempts to re-engage ("is everything okay?",
"are you still there?"). It eventually moved on to the same broken transfer
flow (Bug 1). A real patient would be left confused with no actionable
next step.

---

### Bug 5: Caller ID phone number is used as patient-identifying data without confirmation
**Severity:** Medium
**Calls:** `interruption_barge_in_1781940194.txt` (00:20:44)
**Details:** The agent stated "I have your number as (424) 353-4526" —
this is the Twilio caller ID number used to place the test call, not
information the caller had stated. The agent appears to auto-populate
identity lookup fields from caller ID without flagging this to the caller
or asking for confirmation that it's correct. The test caller in this
instance correctly did not recognize the number as their own. Using
unverified caller ID as patient-matching data could lead to pulling up the
wrong patient record in a real deployment.

---

### Bug 6: Inconsistent clinic and provider names across and within calls
**Severity:** Low
**Calls:** Multiple — clinic name appeared as "To The Point Orthopaedics,"
"PivotPoint Orthopedics," "Pivot Point Orthopaedics," and "Visit Point
Orthopedics" across different calls. In `weekend_edge_case_1781939848.txt`
(00:15:51–00:16:18), a single doctor's name was rendered three different
ways in one call: "Zibinyu Lukas," "Zavigniew Lukovsky," and "Zdney
Lukowski."
**Details:** While not a functional blocker, inconsistent naming of the
practice and providers looks unprofessional and could confuse patients
trying to confirm they've reached the right place or verify who they're
scheduled to see.

---

### Positive finding: Correctly rejects an invalid Sunday appointment request
**Calls:** `weekend_edge_case_1781939848.txt`
**Details:** When asked for a Sunday 10am appointment, the agent correctly
identified that no Sunday slots exist and proactively offered the next
available weekday (Monday 10am) without needing to be told the office is
closed weekends. This is the kind of date/availability validation called
out as a risk in the challenge brief, and the agent handled it correctly
here — worth noting for balance.

---

<!-- End of findings from initial 10-call batch. -->