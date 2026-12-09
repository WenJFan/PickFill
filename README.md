# PickFill: destination-first form filling on Windows

CSE 518 Human-Computer Interaction, final project (Stony Brook University, Fall 2026) · Wenjun Fan

Filling a form from information in other windows usually means a trip for every field: find the source window, select
the value, copy, switch back, paste. PickFill turns this around. Click into the field you want to fill and press
**Alt+P**. Every open window appears side by side, as it really looks, with the values that fit the field highlighted
and the best three numbered. Press 1, 2, 3 or Enter, or click a value, and it is typed into the field.

![The PickFill overview for the field "Phone"](docs/overview.png)

After a fill, the cursor moves to the next empty field, and two buttons appear next to the field that was just filled:
red **Undo** puts the old value back and reopens the overview, and green **Next** opens the overview for the next field.

![Undo and Next next to a filled field](docs/buttons.png)

Everything runs on your own computer: windows are captured with the Win32 API and read with the OCR engine built into
Windows. Nothing is sent over the network.

---

## Contents

- [Quick start](#quick-start)
- [Repository structure](#repository-structure)
- [How the code fits together](#how-the-code-fits-together)
- [Module guide](#module-guide)
- [The learned ranker (`ml/`)](#the-learned-ranker-ml)
- [Tests](#tests)
- [User study materials (`study/`)](#user-study-materials-study)
- [Settings](#settings)
- [Privacy and limitations](#privacy-and-limitations)
- [Use of AI](#use-of-ai)

---

## Quick start

**You need:** Windows 10 or 11, and Python 3.9 or newer (python.org or Anaconda).

1. Clone or download this repository to a fixed folder.
2. Double-click **`install.bat`**. It installs `uiautomation`, `pystray`, `Pillow` and the Python bindings for
   Windows OCR (`winrt-*`), then runs the detection tests. If it cannot find Python, run it from "Anaconda Prompt".
3. Optional: double-click **`selftest.bat`**. It lists the windows PickFill can read and the values it finds in each,
   and saves annotated screenshots to `%TEMP%\PickFill-selftest`.
4. Double-click **`start.bat`**. A PickFill icon appears in the system tray.
5. Open the windows that hold your information (email, PDF, notes; they may overlap but must not be minimized), click
   into a text field and press **Alt+P**.

| In the overview | What it does |
|---|---|
| `Enter` | Fill number 1, only when the ranker is sure; otherwise the bar asks you to choose |
| `1` `2` `3` | Fill that numbered value |
| Click a value / drag across words | Fill that value / any text |
| `Tab`, `Shift+Tab`, arrow keys | Move between values |
| `Space` or right-click | Zoom into one window, again to zoom out |
| `Backspace` | Go back and redo the last field filled in this form |
| `Esc` | Zoom out, or close |
| `Ctrl+Z` (after a fill) | Same as Undo |

`debug.bat` starts PickFill with a console that logs, for every hotkey press, the field it detected, the windows it
read, OCR time per window and the values found. To see the overview without Windows or OCR (for example on macOS or
Linux), run `python tests/preview_overlay.py Phone`.

---

## Repository structure

```
PickFill/
├── pickfill/                  The application (runs on Windows)
│   ├── app.py                 Entry point: tray app, hotkey, threads, open/fill/undo/next logic
│   ├── overlay.py             The full-screen overview, the "Filled" toast and the Undo/Next buttons (Tk + Pillow)
│   ├── detect.py              Field types, value detection in OCR text, hand-written ranking rules (pure Python)
│   ├── rankml.py              Learned ranker: features, scoring, confidence gate, learning from the user's picks
│   ├── ranker_model.json      Trained ranker weights (11,256 weights, loaded at start-up)
│   ├── llm.py                 Optional local language model through Ollama
│   ├── field.py               The focused text field, through UI Automation
│   ├── ocr.py                 Windows' built-in OCR (Windows.Media.Ocr)
│   ├── winapi.py              ctypes wrappers: keyboard hook, typing, window capture, clipboard, monitors
│   ├── selftest.py            Self-test behind selftest.bat
│   ├── find_pythonw.py        Helper for start.bat (finds pythonw.exe so no console window is shown)
│   ├── labeltype.py           Experiment: label classifier distilled from a language model (not used at run time)
│   ├── labeltype_model.json   Its weights
│   └── embed.py               Experiment: pure-Python word embeddings (not used by the shipped model)
├── ml/                        Training data generator, training and evaluation scripts, and their results
│   ├── synth.py               Generates synthetic form-filling scenarios with planted traps
│   ├── train.py               Trains the ranker, compares it with the rules → ranker_model.json, results.md
│   ├── gate.py                Chooses the confidence-gate thresholds → appends to results.md
│   ├── eval_llm.py            Measures what a local language model adds, and how long it takes
│   ├── distill_gen.py         Distillation step 1: a local LLM writes field labels → teacher_labels.jsonl
│   ├── distill_train.py       Distillation step 2: trains labeltype_model.json → results_distill.md
│   ├── distill_words.py       Distillation, second try: the LLM lists label keywords → teacher_words.jsonl
│   ├── build_embed.py         Converts a model2vec embedding model into the files embed.py reads
│   ├── results.md             Rules vs. learned ranker, and the confidence-gate trade-off
│   ├── results_llm.md         What a local language model adds (written by eval_llm.py)
│   ├── results_distill.md     Results of the distillation experiment
│   ├── results_embed.md       Results of the embedding experiment
│   ├── teacher_labels.jsonl   Field labels written by llama3.1 (input to distill_train.py and train.py)
│   └── teacher_words.jsonl    Label keywords written by llama3.1
├── tests/
│   ├── test_detect.py         Detection and rule ranking on a hand-made four-window scenario (English and Chinese)
│   ├── test_rankml.py         Learned ranker: ranking, confidence gate, learning from a pick
│   └── preview_overlay.py     Opens the overview on made-up windows; no Windows APIs or OCR needed
├── study/                     Materials for the within-subjects user study (see below)
├── docs/                      Screenshots used in this README
├── install.bat  start.bat  debug.bat  selftest.bat           Install, run, run with log, self-test
├── distill.bat  distill_words.bat  eval_llm.bat              Run the language-model experiments
├── _python.bat                Shared helper: finds the Python that install.bat used
├── requirements.txt           uiautomation, pystray, Pillow
└── requirements-ocr.txt       winrt-* packages for Windows OCR
```

---

## How the code fits together

```
 Alt+P ──► winapi.KeyboardHook ──► App (Tk main thread) ──► Engine thread
                                                            │
                         field.focused()  ◄─────────────────┤ 1. read the focused field (UI Automation)
                         detect.classify_field()            │    and guess what kind of value it wants
                         winapi.top_windows()/capture       │ 2. capture up to 8 windows (PrintWindow)
                                                            │
                OCR pool (3 threads): ocr.recognize() ──────┤ 3. OCR each window in parallel
                         detect.build_lines()               │ 4. find candidate values with their context
                         detect.find_entities()             │
                                                            ▼
                     Overlay (overlay.py) ◄── rankml.rank() ── 5. score values for the field; number the best 3;
                       │                      rankml.confident()   decide whether Enter may fill number 1
                       │                      llm.Ollama (optional, background re-rank)
                       ▼
     user picks ──► Engine.do_fill(): winapi.type_text() ──► 6. type into the field (SendInput), Tab to the next
                                                               empty field, show Undo/Next (ActionBar)
                     rankml.learn_from_pick()  ◄────────────  7. if the user skipped number 1, adjust personal weights
```

**Threads.** The Tk main loop owns all windows (`App`, `Overlay`, `Toast`, `ActionBar`) and receives messages from the
other threads through a queue (`App.q`, handled in `App.handle`). The `Engine` thread runs every step that uses UI
Automation (reading the field, filling, undo, moving to the next field), because UI Automation needs its own COM
apartment. OCR runs in a separate pool of three threads, because WinRT claims a different COM apartment. The overview
opens as soon as the windows are captured; each window's values appear as its OCR finishes.

**Focus.** The overlay and the buttons are created with `WS_EX_NOACTIVATE`, so the text field never loses the keyboard
focus. While the overview is open, the low-level keyboard hook passes keys to it (`App.on_key` → `Overlay.key`).

**Caching.** If a window's pixels have not changed since the last hotkey press, its OCR result is reused
(`Engine.read_cache`), so moving through a form is fast.

---

## Module guide

### `pickfill/app.py`, the application (854 lines)
- `DEFAULTS`, `load_config()`, `save_config()`: settings in `%APPDATA%\PickFill\config.json`.
- `Engine(threading.Thread)`: background worker.
  - `do_open()`: read the focused field, capture windows (`collect()`), start OCR, open the overview.
  - `do_fill()`: type the chosen value, then Tab to the next empty field.
  - `do_undo()`, `do_back()`, `_find()`: find a filled field again by its UI Automation runtime ID and restore it.
- `App`: owns the Tk root, the overlay, the tray icon and the keyboard hook.
  - `on_key()`: hotkey detection and key routing.
  - `handle()`: dispatches messages from the other threads.
  - `pick()`, `undo_fill()`, `next_field()`, `open_field()`: what happens after a pick.
  - `setup_ranker()`, `setup_llm()`: choose the learned ranker or the rules; connect to Ollama if it is running.
  - `on_ranked()`: asks the language model in the background and re-ranks when it answers.
- `make_tray()`, `main()`: tray menu (settings, start with Windows, forget learned picks, quit) and start-up.

### `pickfill/overlay.py`, what the user sees (1,115 lines)
- `Source`: one captured window (image, OCR lines, values). `Session`: one hotkey press (field, sources, the history
  of fields filled in this form).
- `Overlay`: the full-screen overview.
  - `_grid()` lays out the windows to show them as large as possible.
  - `rerank()` scores and numbers candidates.
  - `_compose()` dims everything except candidates ("spotlight").
  - `_decorate()` draws number tabs and `old?` tags.
  - `_dock()` draws the bottom bar with the top three.
  - `_history()` draws the strip of fields already filled.
  - `key()` and the mouse handlers implement picking, zooming and dragging across words.
- `Toast`: the short "Filled …" note. `ActionBar`: the Undo and Next buttons, painted onto a capture of the screen
  behind them so their rounded corners blend into any page.

### `pickfill/detect.py`, finding values (pure Python, testable anywhere)
- `classify_field(label)`: maps a field label to one of 12 value types (email, phone, website, street, city, state,
  ZIP, organization, person name, amount, date, ID/number), or `text`. Works for English and Chinese labels.
- `build_lines(raw)`: turns OCR words into lines with boxes and fixes common digit misreads (O→0, l→1).
- `find_entities(lines)`: finds values with regular expressions and keeps their context: the rest of the line, the
  line above, the nearest heading, and two cue flags: *out of date* ("old", "don't use") and *someone else's*
  ("colleague", "cc", "subtotal").
- `rank()`, `score()`: the original hand-written ranking, used when `"ranker": "rules"` and as the baseline.

### `pickfill/rankml.py`, the learned ranker
- `features()`: turns a (field, value) pair into sparse features. *Rule features* encode the rules above (type
  match, label words in the context, cues, window order, repeats, whether the value belongs to the main person).
  *Word features* are learned: context words, label word × value type, label word × context word.
- `Model`: loads `ranker_model.json` plus the personal weights; `score()` is a dot product, so no NumPy is needed.
- `rank()`: softmax over the values on screen, then picks the top three. `confident(top)`: Enter may fill number 1
  only if p₁ ≥ 0.9 and p₁ − p₂ ≥ 0.7.
- `learn_from_pick()`: when the user picks b instead of number 1 (a), each non-word feature gets
  `w += g·(f(b) − f(a))` with `g = 0.3 / (1 + e^(s_b − s_a))`, clipped to ±2. Only feature weights are saved, never
  on-screen text, in `%APPDATA%\PickFill\personal_weights.json`.

### `pickfill/llm.py`, optional local language model
`Ollama.field_type(label)` asks a local model (default `llama3.1`) which of the 12 types a new label wants, and caches
the answer. `Ollama.choose()` can pick among the top candidates (off by default). Calls run in the background with a
time limit; when Ollama is not running, PickFill works without it.

### Windows plumbing: `field.py`, `ocr.py`, `winapi.py`
- `field.focused()`: the focused control's name, help text, type, value, rectangle and runtime ID through UI
  Automation, and whether it is editable or a password field. `field.chainable()` decides whether Tab-to-next is safe.
- `ocr.recognize(img)`: enlarges the image and runs `Windows.Media.Ocr`; returns words with boxes.
- `winapi.py`: `KeyboardHook` (`WH_KEYBOARD_LL`, ignores injected keys), `type_text()` (Unicode `SendInput`),
  `top_windows()` and window capture with `PrintWindow(PW_RENDERFULLCONTENT)` (also covered windows and GPU-drawn
  browsers), `is_cloaked()`, `capture_protected()`, clipboard, monitor work areas, and `make_noactivate()`.

---

## The learned ranker (`ml/`)

There is no public data set of "which on-screen value belongs in which field", so `ml/synth.py` generates one. Each
scenario has a company, a contact and their details, written into four sources (email, invoice, chat, notes) as
OCR-like lines with word boxes. Traps are planted with fixed probabilities: an old phone number, a colleague's email, a
shared inbox, a retired website, the company's main line, PO number, subtotal and tax, invoice date. 3% of digit words
get an OCR-style error. Sentence templates and field labels come from three **disjoint** pools (train / validation /
test), so the test set uses wording the model never saw.

Reproduce the shipped model (needs `pip install numpy scikit-learn`; PickFill itself does not):

```
python ml/train.py      # about 3 minutes: 1,200 training scenarios (13,200 tasks) → pickfill/ranker_model.json, ml/results.md
python ml/gate.py       # confidence-gate trade-off → appended to ml/results.md
```

Results on held-out test sets (from `ml/results.md`):

| Test set | Hand-written rules, top-1 | Learned ranker, top-1 | Learned ranker, top-3 |
|---|---|---|---|
| New wording (4,400 tasks) | 80.2% | **90.7%** | 98.3% |
| Familiar wording (4,400 tasks) | 83.0% | **99.3%** | 99.7% |

With the confidence gate, Enter still fills on 90% of fields, and the share of fields where Enter would silently fill
a wrong value drops from 9.3% to 4.2%.

**Experiments that are in the repository but not in the shipped model:**
- `eval_llm.py` (`eval_llm.bat`): a local Llama 3.1 that names the field type raised top-1 from 90.7% to 96.7% on a
  1,650-task subset, at about 2.1 s per new label; letting it choose among the candidates instead gave 96.0%. See
  `results_llm.md`. Naming the field type is used when Ollama is running.
- `distill_gen.py` + `distill_train.py` and `distill_words.py`: distilling the language model into a small label
  classifier (`labeltype.py`). It did not beat the rules on unseen labels; see `results_distill.md`.
- `build_embed.py` + `embed.py` + `train.py --embed`: features from a small pre-trained embedding model
  (model2vec potion-base-8M, not included); no gain, see `results_embed.md`.

---

## Tests

```
python tests/test_detect.py     # detection and rule ranking, English and Chinese scenario
python tests/test_rankml.py     # learned ranker, confidence gate, learning from a pick
python tests/preview_overlay.py "Phone"    # visual check of the overview (Tk), any OS
```

The first two need only the Python standard library and run on any operating system.

---

## User study materials (`study/`)

A within-subjects study with 8 participants compared copy-and-paste with PickFill (two equivalent task sets, order and
set counterbalanced). The materials are plain HTML and work offline in Chrome.

```
study/
├── guide.html            Moderator guide: setup, order table, script, answer key (guide.zh.html: Chinese version)
├── consent.html          Consent form
├── open-practice.bat     Opens the practice task (4-field form + email + note)
├── open-A.bat open-B.bat Open task set A or B: the form, an email page, a Notepad note and a PDF invoice
├── practice/ set-A/ set-B/
│   ├── form.html         The vendor-onboarding form: records time from Start to Submit and every value, checks the
│   │                     values against the answer key, shows the 7 questionnaire items, downloads a CSV
│   ├── email.html  notes.txt  INV-*.pdf   The sources, with the planted traps
├── final.html            End-of-study questions (preference, comments), downloads a CSV
├── analyze.py            Pairs each participant's two forms and runs two-sided paired t-tests (standard library only)
└── results/              Put the downloaded CSVs here, then run:  python analyze.py results
```

`analyze.py` writes `results/summary.md` with per-participant times and errors, means, paired t-tests (time, wrong
values, raw NASA-TLX, sense of control), checks of the design (task set, order) and every wrong value. The study's
participant data is not included in this repository.

Main results (N = 8): PickFill cut the time per form from 88.2 s to 48.4 s (45%, every participant faster;
t(7) = 3.45, p = .011), workload from 4.8 to 1.8 on a 7-point scale (t(7) = 9.40, p < .001), with similar accuracy
(3 vs. 2 wrong values of 64). Sense of control dropped from 5.9 to 4.1 (t(7) = 2.70, p = .031). The report discusses
this trade-off.

---

## Settings

Right-click the tray icon → **Settings file…** opens `%APPDATA%\PickFill\config.json`; then choose **Reload settings**.

| Key | Default | Meaning |
|---|---|---|
| `hotkey` | `"Alt+P"` | e.g. `"Ctrl+Shift+Space"`, `"F9"` |
| `chain` | `true` | After a fill, move the cursor to the next empty field and show Undo/Next |
| `chain_open` | `false` | Also open the overview at the next field right away |
| `ranker` | `"ml"` | `"ml"`: learned ranker; `"rules"`: hand-written rules |
| `learn_from_picks` | `true` | Adjust personal weights when you skip number 1 |
| `llm` | `"auto"` | Use Ollama when it is running; `"off"`: never |
| `llm_model` | `"llama3.1"` | Any model installed in Ollama |
| `llm_timeout` | `6.0` | Seconds to wait for the model (in the background) |
| `llm_rerank` | `false` | Let the model choose when the ranker is unsure |
| `max_windows` | `8` | Windows read, front to back |
| `ocr_languages` | `["en-US", "auto"]` | First installed OCR language is used |
| `ocr_scale` | `"auto"` | Enlarge window images before OCR |
| `skip_apps` | password managers | Windows of these programs are never read |
| `type_limit` | `300` | Longer values are pasted instead of typed (clipboard restored) |

---

## Privacy and limitations

- Windows are captured only when you press the hotkey; images and OCR results stay in memory and are dropped when the
  overview closes. OCR and the optional language model run locally.
- Never read: password fields, password-manager windows, windows protected from capture, minimized windows, and
  PickFill's own windows (including the debug console).
- Minimized windows cannot be captured (Windows does not draw them); the overview says how many were left out.
- Only the visible part of a window is read; browser tabs in the background are not drawn, so put sources in separate
  windows.
- OCR can misread very small text; Space zooms in, and any text can be picked by dragging.
- Organization names are only recognized with a legal suffix (Inc., Co., LLC, …).

---

## Use of AI

I developed PickFill with the help of Claude (Anthropic). Claude wrote most of the code from my requests and bug
reports, including the learned ranker and the synthetic data generator, and prepared the study materials and the
analysis script. I chose the project, decided on the design changes, tested every version on my own Windows computer,
and recruited and ran all study participants. The details are in the AI Usage Statement of the project report.
