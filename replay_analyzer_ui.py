"""Run the local Replay Analyzer desktop window."""

from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import asdict, dataclass
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

from replay_analyzer import analyze_replay

LAST_ATTEMPT = Path(__file__).with_name("last_attempt.json")


@dataclass(frozen=True)
class Attempt:
    replay: str = ""
    spreadsheet: str = ""
    tab: str = ""
    cell: str = ""
    suppress_self_kos: bool = False
    suppress_passive_kos: bool = False


def load_attempt(path: Path) -> Attempt:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return Attempt()
    defaults = asdict(Attempt())
    if not isinstance(data, dict) or any(
        name not in defaults or type(value) is not type(defaults[name])
        for name, value in data.items()
    ):
        raise ValueError("Saved form values are invalid.")
    return Attempt(**data)


def save_attempt(path: Path, attempt: Attempt) -> None:
    file = NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent,
        prefix=".last_attempt-", suffix=".json", delete=False,
    )
    temporary_path = Path(file.name)
    try:
        with file:
            json.dump(asdict(attempt), file)
        temporary_path.replace(path)
    finally:
        temporary_path.unlink(missing_ok=True)


def analyze_and_export(attempt: Attempt) -> str:
    from sheets_export import export_replay, parse_starting_cell, spreadsheet_id_from_input

    replay = attempt.replay.strip()
    spreadsheet = attempt.spreadsheet.strip()
    tab = attempt.tab.strip()
    cell = attempt.cell.strip() or "A1"
    if not replay:
        raise ValueError("Enter a replay link.")
    spreadsheet_id_from_input(spreadsheet)
    if not tab:
        raise ValueError("Enter the name of the destination tab.")
    parse_starting_cell(cell)

    teams = analyze_replay(
        replay,
        credit_self_kos_to_no_one=attempt.suppress_self_kos,
        credit_passive_kos_to_no_one=attempt.suppress_passive_kos,
    )
    return export_replay(teams, spreadsheet, tab, cell)


def main() -> None:
    try:
        import tkinter as tk
        from tkinter import ttk
    except ImportError as error:
        raise SystemExit(
            "Tkinter is required. For Homebrew Python 3.14, install it with "
            "brew install python-tk@3.14."
        ) from error

    root = tk.Tk()
    root.title("Replay Analyzer")
    root.minsize(560, 0)
    root.columnconfigure(0, weight=1)
    form = ttk.Frame(root, padding=20)
    form.grid(sticky="nsew")
    form.columnconfigure(1, weight=1)
    status = tk.StringVar()
    try:
        saved = load_attempt(LAST_ATTEMPT)
    except (OSError, ValueError) as error:
        saved = Attempt()
        status.set(f"Could not restore the last attempt. {error}")

    replay = tk.StringVar(value=saved.replay)
    spreadsheet = tk.StringVar(value=saved.spreadsheet)
    tab = tk.StringVar(value=saved.tab)
    cell = tk.StringVar(value=saved.cell)
    suppress_self_kos = tk.BooleanVar(value=saved.suppress_self_kos)
    suppress_passive_kos = tk.BooleanVar(value=saved.suppress_passive_kos)

    for row, (label, variable) in enumerate((
        ("Replay link", replay),
        ("Google Sheets link", spreadsheet),
        ("Google Sheets tab", tab),
        ("Starting cell (blank uses A1)", cell),
    )):
        ttk.Label(form, text=label).grid(row=row, column=0, sticky="w", padx=(0, 12))
        ttk.Entry(form, textvariable=variable, width=48).grid(
            row=row, column=1, sticky="ew", pady=5,
        )

    ttk.Checkbutton(form, text="Suppress self-KO credit", variable=suppress_self_kos).grid(
        row=4, columnspan=2, sticky="w", pady=(10, 0),
    )
    ttk.Checkbutton(form, text="Suppress passive KO credit", variable=suppress_passive_kos).grid(
        row=5, columnspan=2, sticky="w",
    )

    executor = ThreadPoolExecutor(max_workers=1)
    pending: Future[str] | None = None

    def update_buttons(*_args: str) -> None:
        run_button.state(["!disabled"] if pending is None and spreadsheet.get().strip()
                         else ["disabled"])
        clear_button.state(["!disabled"] if pending is None else ["disabled"])

    def clear_all() -> None:
        try:
            LAST_ATTEMPT.unlink(missing_ok=True)
        except OSError as error:
            status.set(f"Could not clear the saved attempt. {error}")
            return
        for field in (replay, spreadsheet, tab, cell):
            field.set("")
        suppress_self_kos.set(False)
        suppress_passive_kos.set(False)
        status.set("")

    def finish_attempt() -> None:
        nonlocal pending
        if not pending.done():
            root.after(100, finish_attempt)
            return
        try:
            status.set(f"Exported replay to {pending.result()}.")
        except Exception as error:
            status.set(f"Could not analyze and export. {error}")
        finally:
            pending = None
            update_buttons()

    def start_attempt() -> None:
        nonlocal pending
        attempt = Attempt(
            replay=replay.get(), spreadsheet=spreadsheet.get(), tab=tab.get(), cell=cell.get(),
            suppress_self_kos=suppress_self_kos.get(),
            suppress_passive_kos=suppress_passive_kos.get(),
        )
        try:
            save_attempt(LAST_ATTEMPT, attempt)
        except OSError as error:
            status.set(f"Could not save this attempt. {error}")
            return
        status.set("Analyzing and exporting. Complete Google sign-in if your browser opens.")
        pending = executor.submit(analyze_and_export, attempt)
        update_buttons()
        root.after(100, finish_attempt)

    def close_window() -> None:
        if pending is None:
            root.destroy()

    run_button = ttk.Button(form, text="Analyze and export", command=start_attempt)
    run_button.grid(row=6, column=1, sticky="e", pady=(16, 8))
    clear_button = ttk.Button(form, text="Clear all", command=clear_all)
    clear_button.grid(row=6, column=0, sticky="w", pady=(16, 8))
    ttk.Label(form, textvariable=status, wraplength=510).grid(
        row=7, columnspan=2, sticky="w",
    )
    spreadsheet.trace_add("write", update_buttons)
    update_buttons()
    root.protocol("WM_DELETE_WINDOW", close_window)
    try:
        root.mainloop()
    finally:
        executor.shutdown()


if __name__ == "__main__":
    main()
