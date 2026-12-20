# neva

Scraper family for NeVA, the National e-Vidhan Application of the state legislatures (catalogue id L03). Each house has its own
site, `<house>.neva.gov.in`. The family collects, for each sitting of each session:

- the questions (starred, unstarred, short notice): number, subject, text, member, ministry, department, and the link to the
  answer PDF;
- the list of business (agenda items, with their PDFs);
- the papers laid on the table (with their PDFs);
- the verbatim debate PDF;
- one `sitting` record with the date and the counts.

The answers are in the PDFs. The `docs` task puts the PDFs in the bucket (see "Projects and tasks").

## Already in the lab (checked 2026-12-11)

| Where | What | Count |
|---|---|---|
| scrape_hub `projects` | No project on a `neva.gov.in` host. `delhi-sites-assembly` (city-sites) reads delhiassembly.delhi.gov.in, which is not NeVA. | 0 NeVA projects |
| scrape_hub `civic-officials-depts` | Member lists of 9 houses (arla, gujarat, hpvs, hrla, jhla, jkla, pvs, uplc, wbla), read by `civic-officials/dforms/_leg_neva.py`. Members only: no questions, business or debates. | 945 records |
| `civic` database | `civic.legislator`: the same members. | not counted |
| `archive` family | Some NeVA HTML pages (home pages, contact directory, question landing pages, captured 2026-11-05 and 2026-11-06). No question lists. The box role cannot read `archive.capture`, so there is no count. | not counted |
| `parliament` family | Lok Sabha and Rajya Sabha questions. Not the state houses. | not counted |
| `tender_dash.sources`, the `ws_*` databases | No NeVA source or table. | 0 |
| s1d-labs repos | `civic-officials` (member lists) and `archive/targets/*.txt` (host names). No question scraper. | |

So this family collects nothing that the lab has already. It does not read the member lists again.

## The source

- 38 hosts in all: the 36 house sites linked from https://neva.gov.in/Home/NeVA (2026-12-11), plus `jhla` (Jharkhand) and
  `jkla` (J&K), which civic-officials reads. The catalogue counts 78 hosts: each house also has a `cms<house>` host, which is the
  login of the house staff. This family does not use those hosts.
- The house sites answer the box (an Indian IP) and GitHub runners with no proxy. `neva.gov.in` itself answers only from India (it is not used).
- No login, no captcha. The pages are ASP.NET; the site keeps the house and the language in a session cookie. The first request
  to the home page sets it. Without it, the dates call gives an empty list.
- The family reads the HTML fragments that the site's own pages load:

| Call | Gives |
|---|---|
| `/Questions/FetchDataList?LstItem=0&Type=0` | the assemblies of the house (a `<select>`) and the sessions of the current assembly |
| `/Questions/SessionList?AssemblyId=A` (JSON) | the sessions of an assembly |
| `/Home/SessionChangeNew?AssemblyId=A&SessionId=S` (JSON) | the sitting dates of a session |
| `/Home/DigitalLibrarySearchList?AssId&SessId&filterType=0&sesiondatetid=D` | all questions of a sitting (`filterType` is the question type: 0 all, 1 starred, 2 unstarred, 3 short notice) |
| `/Business/FetchDataListLobBySearch?AssId&SessId&SessDateId=D` | the list of business |
| `/Business/FetchDataListPapersToBeLaidBySearch?...` | the papers laid |
| `/Business/FetchDataListVerbatimDebatesBySearch?AssId&SessId&SessDateId` | the debate PDF |
| `/Home/ChangeInEngCulture?lang=7C4F28F6-...&langCulCode=en-US` | English labels and dates ("07/Dec/2026") |

- The PDFs are on one shared host, `cms.neva.gov.in/NeVA/<STATE>/FileStructures/...`.
- The houses fill the system in different amounts. Himachal (hpvs) and Bihar (bla) give full question lists with answer PDFs.
  Some houses list sessions but no questions. The first full run will give the counts per house.
- Terms: the copyright policy of neva.gov.in says: "Contents of this website may not be reproduced partially or fully, without
  due permission from Ministry of Parliamentary Affairs, Government of India. If referred to as a part of another website, the
  source must be appropriately acknowledged." So the records stay in private storage, except during the full run (trideep's decision). Reports cite NeVA as the source.

## Projects and tasks

- One project per house: `neva-<house>`, target `<house>.neva.gov.in`. One queue item per session (key `<asm>-<sess>`).
- The newest session of each house gets the ISO week in its key (`14-13@2026w50`). The weekly setup run then collects it again,
  because new sittings and answers come there. The session before it gets the month in its key (`14-12@2026m12`), so it is
  collected again each month. Older sessions are collected once.
- `discover.py` lists the sessions into `houses.json`. The setup workflow runs it every Monday (02:30 UTC) before
  `setup_family.py`. A house that does not answer keeps its committed entry. GitHub can start a scheduled run hours late: the
  run of 2026-12-14 started at 17:46 UTC. The last step of the workflow keeps the schedule on, because GitHub stops the
  schedule of a public repo after 60 days without activity.
- Task `crawl` (`python crawl.py`): one session. For each sitting: 4 requests (questions, business, papers, debate). Each item
  starts with 3 requests (home page, English, dates).
- Each house project also has one `extras` item each week (`extras@2026w50`). It reads the house-wide lists: the bills of
  each assembly (`/Bill/FetchDataListBillsBySearch`) and the committee reports of the 4 categories
  (`/Committee/FetchCommitteeReport`). Records: kind `bill` (id `<house>/<asm>/bill/<bill number>`) and kind
  `committee_report`. Most houses list only the bills of the current assembly. On 2026-12-12: Himachal 45 bills, Bihar 20
  bills and 20 committee reports, Madhya Pradesh and Rajasthan no committee reports.
- Project `neva-docs`, target `cms.neva.gov.in`, task `docs` (`python crawl.py docs`): one item per sitting, and one
  `extras` item per house. It reads the lists again and puts each PDF in the bucket (`pdf/<STATE>/FileStructures/...`),
  with one `document` record each (URL, size, sha256). One Himachal sitting (2026-11-21) gave 81 PDFs, 145 MB, in 232 s.
  - `NEVA_DOC_KINDS` (pool env) selects the PDFs: debate, business, paper, bill and committee_report. That is about
    43,400 PDFs, about 100 GB.
  - The answer PDFs of questions are not in the pool. `fetch_answers.py` gets them on the team box, because a file takes about
    0.5 s there and about 5 s on a GitHub runner. It had 187,134 PDFs to get on 2026-12-18. A sample
    of 25 PDFs for each house gives about 150 GB (100 to 190 GB). An earlier estimate of 480 GB was wrong.
    - The files go to `from-box/neva/answers/pdf/<STATE>/...` in the bucket. The list of them is `ws_trideep`, table
      `neva.answer_pdf` (`url`, `status`, `key`, `bytes`, `sha256`, `reason`, `at`).
    - Run it again to go on. A cron job on the box runs it each Tuesday at 08:00 IST, for the sessions of the Monday run.
    - It uses 5 connections, and `neva-docs` uses 3. Together that is 8, the limit of the lab for one site.
    - It stops after 10 answers in a row with HTTP 403 or 429.
    - It does not use a proxy. In a test on 2026-12-18 the direct way was the fastest (10.9 files each second, against 6.8
      through Indian proxies and 1.0 through US proxies).
  - The items come from `docs.json` (`done.py`): 2,538 sittings with PDFs that are not in the zips of the GitHub run.
  - Each week, `neva-docs` also gets one item for the newest session of each house, and each month one item for the session
    before it. These items find the PDFs of new sittings.
  - The task asks the hub which PDFs it has (`hub.known`) and downloads only the others. It records the PDFs in batches of 20.
    An item that stops goes on from that point in the next run.
  - One PDF with no answer does not stop the item. The item fails at its end and runs again for that PDF only. After 5 attempts
    the PDF goes to the failure list (`pdf_missing`). Five PDFs in a row with no answer stop the item.
  - Before 2026-12-18, one dropped download failed the full item and lost its records. The Odisha committee list (2,105 PDFs)
    started again more than 100 times, and `neva-docs` uploaded about 406 GB for 144 GB of files.
- Speed (lab rule 4): `max_workers=2`, `threads=1`, `delay_ms=2000`. `neva-docs` has `max_workers=3`. The task also waits at least 2 s after each request.
  A 403, 429 or 503 answer, or no answer, fails the item; the hub retries it later.

### Records

| kind | record id | fields |
|---|---|---|
| `question` | `<house>/<asm>/<sess>/<sitting>/q/<S, U or SN><number>` | `number` (an integer; the text if the house writes letters in it), `type` (`STARRED`, `UNSTARRED`, `SHORT NOTICE`, or the text of the house), `subject`, `question_text`, `members` (a list; one name in each question of the pilot), `member_ac_no` (Bihar gives the seat number), `ministry`, `department`, `pdf` (the answer), `pdf_regional` (the answer in the language of the house), `row` |
| `business` | `.../<sitting>/business/<n>` (`n`: place in the list, from 0) | `row` (the first cell: "2.1"; Haryana sometimes writes the mover there), `text`, `pdfs` |
| `paper` | `.../<sitting>/paper/<n>` | `row` ("4.1.1"), `text`, `pdfs` |
| `debate` | `.../<sitting>/debate/<n>` | `pdf` |
| `sitting` | `<house>/<asm>/<sess>/<sitting>` | `counts` (questions, business, paper, debate) |
| `document` (task `docs`) | `doc/pdf/<path>` | `url`, `of`, `record`, `key`, `bytes`, `sha256` |

All records also have `house` (the host code, for example `hpvs`; `houses.json` gives the name), `assembly_id`,
`session_id` (the number that the site uses, not the number of the session), `session_name`, `sitting_id`, `date` (the date
of the sitting, ISO) and `date_text`. The text of questions and business is in the language of the house (Hindi, Bengali, ...). The text
keeps one line for each paragraph, list item or table row.

Some questions and answers give the names of private persons (for example, the persons who received a grant). Do not
publish these names. Do not make a list or a search of persons from these records (lab rule 3). The members who ask the
questions act in their public role.

## Until the family is on scrape.s1d.me: records in GitHub

The family is not on the hub yet, so nothing goes to the hub (trideep, 2026-12-11). `to_files.py` runs the same crawl without
the hub. It writes one file per session, `<house>/<asm>-<sess>.jsonl`, one record per line (`{"id": ..., ...}`), sorted by id.

- The files go to the repo `insightLegion/neva-data`. Its `scrape` workflow checks out this repo, lists the sessions of
  the house again (`discover.py <house>`), runs `to_files.py`, and commits the files. Start it by hand: Actions, scrape,
  Run workflow (houses, sessions per house, and the branch of this repo).
- `house:N` in the houses input runs one house in N jobs (`to_files.py --part I/N`: every Nth session). At most 8 jobs run
  at once, because all house sites are one server (45.127.75.72). 8 is the hub's default limit for one target.
- The repo is private because of the copyright policy above. trideep made it public on 2026-12-11 for the free Actions
  time of the full run. It goes back to private when the runs end.
- Size: GitHub asks to keep a repo under 1 GB. Git packs these files about 6 times smaller: the 11.5 MB of pilot files pack
  to 1.9 MB. `to_files.py` stops when the files pass 4,500 MB (`NEVA_MAX_MB`), about 730 MB in git. The PDFs do not go to
  git (see "Text of the PDFs").
- A session file that exists is not read again, except the newest session of each house. So a cut run goes on where it stopped.
- The record ids and fields are the same as in the hub. The files can go to the hub later without a change.
- The code is in this repo, `s1d-labs/neva`. The workflows of neva-data check out this repo.
- The runs in neva-data stopped on 2026-12-12 (trideep's instruction). The `pdf` and `scrape` workflows there are disabled,
  and the repo is private again. The repo is not deleted.
- Where the data is now:
  - Bucket `s1d-labs-trideep`, `from-box/neva/neva-data/`: the record files and the text files.
  - The same bucket, `from-box/neva/pdf/<house>/`: the PDF zip files of the releases.
  - The same bucket, `from-box/neva/git/`: the git history of both old repos (git bundles).
  - Postgres `ws_trideep`, schema `neva`: 264,251 records and the text of 21,095 PDFs (5 houses).
- The PDF run did about 9 % of the 233,671 PDFs. The rest waits for the family on scrape.s1d.me. Then the `docs`
  task reads them and puts the PDFs in the bucket through the hub.
- The hub does not collect again what the GitHub run has. `done.py <neva-data folder>` writes two lists into this repo:
  - `done.json`: the sessions with a record file. `family.py` does not seed them. The newest session of each house is
    seeded again, for new sittings. On 2026-12-12: 2,402 sessions done, 37 to seed.
  - `done-pdfs.txt.gz`: the bucket path of each PDF with text (21,075). The `docs` task does not fetch them
    (metric `pdf_done_before`).
  - The lists hold session keys and paths only, not record text.
- `load_pg.py` puts the files into Postgres (schema `neva`, tables `record` and `pdf_text`). It empties the two tables
  first. Run it in a team box: `python3 -I load_pg.py <neva-data folder> [database]`. The default database is `ws_trideep`.

### Text of the PDFs in the bucket (2026-12-20)

- `ocr_vm.py` reads the text of the PDFs in the bucket on a lent machine with 64 cores. It uses the rules of `pdf_text.py`,
  with up to 500 OCR pages and 2,000,000 characters for one PDF.
- 210,119 PDFs: 149,266 different answers and 16,242 different documents of `neva-docs`. A PDF that many records share is read once.
- The machine gets no key. `jobs` makes a link for each PDF that stops to work after 3 days.
- The box copies the text every 10 minutes. At the end it loads `neva.pdf_text` in `ws_trideep` and puts `text.jsonl.gz` and
  `links.jsonl` in the bucket (`from-box/neva/ocr/`).
- `load_pg.py` empties `neva.pdf_text`. After a run of `load_pg.py`, run `ocr_vm.py load` again.

### First runs on the hub (2026-12-13)

- trideep added the family `neva` on scrape.s1d.me. The pool runs it on GitHub runners (`Sarthak-Sidhant/scrape-runner`).
- Pilot (setup run 49060855689, houses hpvs and bla): 4 items, all done in 4 minutes, 89 requests, no failure.
  - The newest session of each house gave the same 1,752 record ids as the GitHub run in `ws_trideep`, with the same
    counts for each kind.
  - The `extras` items gave 45 bills (hpvs), and 20 bills and 20 committee reports (bla).
- Full setup (run 49061535607): 2 items for each house project, and 2,574 items for `neva-docs`. `hla` (no answer) and
  `mhlc` (HTTP 500) kept their old session lists.
- After 15 minutes: all 72 house items done. `neva-docs` had 16 sittings done: 90 PDFs, 615 MB, and 27 links with HTTP 404
  (failure kind `pdf_missing`). At this speed (2 workers), the 2,574 docs items take about 40 hours.
- `civic-officials` (another family) reads the member lists of 9 NeVA houses (`/ContactDirectory/FetchMembersList`). This
  family does not read members, so the two do not overlap.

### Pilot (2026-12-11)

Run 48724326702 of neva-data read the newest session of each of the 36 houses. All 37 jobs passed.

- 6,527 records: 4,496 questions, 1,456 business, 394 papers, 19 debates and 162 sittings; 11,535,921 bytes of files.
- 12 houses gave questions in their newest session: mpla 1,749, bla 928, jkla 616, hpvs 376, pvs 232, blc 172, asla 140,
  dla 140, uplc 53, arla 44, tnla 25, raj 21. The other 24 houses gave none.
- The crawl steps took 2,579 s for 756 requests: 3.41 s for each request, with the 2 s pause.
- A check against the first pilot of the same day found no lost text. The first parser made 4 false questions (Assam) and
  split tables inside business rows into false rows (Haryana, Punjab, Rajasthan). It also gave 127 records an id that
  another record had. The code now prevents these errors.

### A full run (estimate, 2026-12-11)

| Item | Value | Source |
|---|---|---|
| Sessions | 2,403 (439 with no sitting; Assam lists one session twice, which counts once) | `houses.json`, and the dates call for each session |
| Sittings | 20,585 | the same calls |
| Requests | 89,549: 3 for each session, 4 for each sitting | calculation |
| Crawl time | about 85 hours (3.41 s for each request) | pilot |
| Longest houses | raj 11 hours, gujarat 10.5 hours, hpvs 8 hours: more than one 5-hour job | calculation |
| Files | about 1.5 to 2.3 GB | pilot bytes for each sitting, for all houses together or for each house |
| In git | about 240 to 370 MB | the pilot files pack 6.2 times smaller |
| Largest file | about 33 MB (mpla session 10-92, 32 sittings); GitHub refuses files over 100 MB | pilot rate of mpla |

- The size is a high estimate. Many old sessions have sitting dates but no lists. All text records fit in one repo under 1 GB.
- Actions time: about 5,100 minutes. GitHub Free gives an account $12 of Actions each month for private repos, about 2,000
  Linux minutes. Public repos run free (docs.github.com/en/billing/reference/product-usage-included, 2026-12-11).
- The sitting dates go from 1952 (raj, hpvs) to the sittings set for December 2026. In some houses the last sitting in
  NeVA is old: arla 2020, tsla and tslc 2019, kla and klc 2021, kerala 2022, goa 2023.

## Check

```
python -m venv ~/.venvs/neva && ~/.venvs/neva/bin/pip install -r requirements.txt pytest \
  "scrape-hub-client @ git+https://github.com/s1d-labs/runner@sdk-stable#subdirectory=sdk"
~/.venvs/neva/bin/python -m pytest tests -q                  # parsers, on saved pages
~/.venvs/neva/bin/scrape-check --items 1 --project neva-hpvs  # setup and one session against a local stand-in hub
~/.venvs/neva/bin/scrape-check --items 3 --timeout 1500 --project neva-hpvs  # three sessions: give a longer time budget
~/.venvs/neva/bin/python crawl.py --local hpvs 14 13          # one session, records to stdout
```

The `check` workflow runs the tests and the scrape-check on every push.

- A Himachal session took 253 s to 281 s in the check.
- With the default budget (600 s), the task stops new claims after 400 s. So `--items 3` needs `--timeout 1500`.
- The check with `--items 3 --timeout 1500` passed on 2026-12-11 (commit 1300a5d): 0 failed, 0 warnings.
  It stored 3,012 records of 3 sessions. The rerun stored the same 3,012 ids.

## Decisions

| Date | Decision | Why |
|---|---|---|
| 2026-12-11 | Read the Digital Library question list per sitting, not the "Questions" page. | It gives all question types in one call, with English member, ministry and department names. |
| 2026-12-11 | Switch each session to English. | Dates become "07/Dec/2026" in every house. The text of the questions does not change. |
| 2026-12-11 | One crawl item = one session. One docs item = one sitting. | A session takes about 2 minutes on average, and not more than about 19 minutes (raj 1-5, 84 sittings; estimate). The PDFs of one session can take hours. |
| 2026-12-11 | PDFs in their own project (target `cms.neva.gov.in`). | All houses keep their PDFs on that one host. One project caps the workers on it. |
| 2026-12-11 | No proxy. | The house sites answer the box and GitHub runners (the `check` workflow and the pilot, 2026-12-11). |
| 2026-12-11 | The question fields have the names of the parliament families: `number`, `type`, `members`, `subject`, `question_text`, `ministry`, `pdf`, `date`. | FAMILIES.md gives `parliament-ls` and `parliament-rs` as the model for the record shape. With the same names, one query can read the three sources. |
| 2026-12-11 | Read only the top-level rows of a list. | Some questions hold a table (Assam). Its rows stay in the text of the question. They are not other questions. |
| 2026-12-11 | The id of a business or paper record is its place in the list, not its first cell. | The first cells repeat in some houses (Haryana: "A MINISTER"; Rajasthan: "1" under each heading, or empty). |
| 2026-12-11 | Read the date from the start of the date text. | Some houses add words after the date ("25/Sep/2026 2nd sitting"). |
| 2026-12-11 | Records in a private GitHub repo until the family is on the hub; no PDFs there. | trideep's instruction; the copyright policy; the 1 GB limit. |
| 2026-12-11 | The full run goes on the Actions of neva-data. The repo is public during the run, then private again. | trideep's instruction: a public repo gets free Actions time. |
| 2026-12-11 | At most 8 crawl jobs at once; a long house runs in 2 to 4 jobs (`house:N`). | All house sites are one IP (45.127.75.72), and 8 is the hub's default limit for one target. A job must end in 5 hours. |
| 2026-12-11 | The text of the PDFs comes from `pdf_text.py` on GitHub runners, at most 4 jobs at once. | Lab rule: OCR runs on runners, not on the box. All PDFs are on one IP (cms.neva.gov.in, 45.127.75.73). |
| 2026-12-11 | A PDF page keeps its own text only when it is real Unicode text. Other pages go to OCR. | NeVA PDFs have fonts without a Unicode map, old fonts (Kruti Dev, Latin-1 Tamil), broken maps and text in drawing order. |
| 2026-12-11 | The PDFs go as zip files to the releases of neva-data (`pdf-<house>`), not to the bucket. | A release needs no key in GitHub and has no total size limit. The bucket key must not go to GitHub. |
| 2026-12-12 | Stop the runs in neva-data. Copy its files, releases and history to the bucket and to `ws_trideep`. The code goes to `s1d-labs/neva`. | trideep's instruction. The records must stay private, so the rest of the PDFs wait for the hub, not for Actions in a public repo. |
| 2026-12-11 | One text file for each sitting, and at most 300,000 characters of text for one PDF. | GitHub refuses files over 100 MB. A paper laid can have hundreds of pages. |

## Not done

- No full run. It needs about 85 hours of crawl time (see the estimate). trideep decides where it runs: the hub (free
  minutes on a public `s1d-labs` repo), the box (`to_files.py` in tmux, then a push to neva-data), or the Actions of
  neva-data (more than the free minutes of one month).
- The family is not on scrape.s1d.me. trideep adds it: scrape.s1d.me, Runners, Families, Add a family, name `neva`. Then copy
  this code into `s1d-labs/neva` and run the setup workflow.
- OCR reads at most 100 pages of one PDF. The other pages of a long scan have no text (`pages_not_read`).
- Bulletins: `/Business/FetchDataListBulletinBySearch` answers HTTP 500 in Himachal. Not collected.
- Members: the site has no member list call, only one page per member (`/Member/Details/<id>`) with contact details.
  Not collected.
- `hla.neva.gov.in` does not answer (connection error, 2026-12-11). `mhlc.neva.gov.in` answers HTTP 500 for the session list.
- Members (the `member` field) are names as the house writes them. No link to candidate or MLA ids yet. Bihar gives the
  seat number (`member_ac_no`).
