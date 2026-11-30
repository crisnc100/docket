import typer

app = typer.Typer(no_args_is_help=True, help="Vendor invoices: generate, read and evaluate.")


@app.command("read")
def read(
    pdf: str = typer.Argument(..., help="The invoice PDF."),
    erp: str = typer.Option("config/erp", help="Folder holding the demo ERP's records."),
) -> None:
    """Read an invoice's fields and line items with rules only. No services, no model."""
    import json
    from pathlib import Path

    from docket.invoices.erp_data import load_erp
    from docket.invoices.reader import read_invoice

    path = Path(pdf)
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise typer.BadParameter(str(exc), param_hint="pdf") from exc
    reading = read_invoice(data, load_erp(Path(erp)))
    typer.echo(json.dumps({"file": path.name, **reading.to_json()}, indent=1, ensure_ascii=False))


@app.command("generate")
def generate(seed: int = typer.Option(...), output: str | None = None) -> None:
    """Generate a seed of invoices with gold labels and digests."""
    from pathlib import Path

    from docket.invoices.corpus import generate as generate_seed

    destination = Path(output) if output else Path(f"corpus/invoices/seed-{seed}")
    labels = generate_seed(seed, destination)
    typer.echo(f"Generated {len(labels)} invoices: {destination}")


@app.command("eval")
def evaluate(
    set_name: str = typer.Option(
        "seed-23", "--set", help="seed-21, seed-23, wild, blind or blind-2."
    ),
    crops: str = typer.Option(
        "replay", help="Wild and blind box judge: replay the recorded crops, or run poppler."
    ),
) -> None:
    """Run the field eval and write its report to evals/invoices/."""
    from docket.invoices.field_eval import SETS, write
    from docket.invoices.field_eval import evaluate as run

    if set_name not in SETS:
        raise typer.BadParameter(f"choose one of {', '.join(SETS)}", param_hint="--set")
    if crops not in {"replay", "poppler"}:
        raise typer.BadParameter("replay or poppler", param_hint="--crops")
    report = run(set_name, crops=crops)
    json_path, md_path = write(report)
    typer.echo(f"Wrote {json_path} and {md_path}")


@app.command("check")
def check(
    pdf: str = typer.Argument(..., help="The invoice PDF."),
    erp: str = typer.Option("config/erp", help="Folder holding the demo ERP's records."),
    as_of: str | None = typer.Option(None, help="Judge the invoice date as of this day (ISO)."),
    suggestions: bool = typer.Option(False, help="Ask the model to fill missing required fields."),
) -> None:
    """Read an invoice, match its vendor and PO, run the 14 controls and decide: post, or hold
    with the first failing reason. Suggestions use the model and the shared budget ledger."""
    import json
    from datetime import date
    from pathlib import Path

    from docket.invoices.controls import check_invoice
    from docket.invoices.erp_data import load_erp

    path = Path(pdf)
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise typer.BadParameter(str(exc), param_hint="pdf") from exc
    try:
        day = date.fromisoformat(as_of) if as_of else date.today()
    except ValueError as exc:
        raise typer.BadParameter("a date such as 2026-11-30", param_hint="--as-of") from exc
    records = load_erp(Path(erp))
    review = {}
    if suggestions:
        import asyncio
        from decimal import Decimal

        from anthropic import APIStatusError

        from docket.invoices.suggest import RECORDINGS, check_with_suggestions, invoice_gateway
        from docket.llm.gateway import Mode
        from docket.llm.replay import ReplayStore
        from docket.settings import Settings

        settings = Settings()

        def gateway():
            budget = Decimal(str(settings.docket_run_budget_usd))
            return invoice_gateway(settings, Mode.LIVE, ReplayStore(RECORDINGS), budget)

        try:
            reading, decision, result = asyncio.run(
                check_with_suggestions(data, records, day, gateway)
            )
        except APIStatusError as exc:
            typer.echo(f"Invoice model request failed (HTTP {exc.status_code}).", err=True)
            raise typer.Exit(1) from None
        except (KeyError, ValueError) as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(1) from None
        review = {"suggestions": result.to_json()}
    else:
        reading, decision = check_invoice(data, records, day)
    typer.echo(
        json.dumps(
            {
                "file": path.name,
                "as_of": day.isoformat(),
                **decision.to_json(),
                "reading": reading.to_json(),
                **review,
            },
            indent=1,
            ensure_ascii=False,
        )
    )


@app.command("outcomes")
def outcomes(
    set_name: str = typer.Option(
        "seed-23", "--set", help="seed-21, seed-23, wild, blind or blind-2."
    ),
) -> None:
    """Run the outcome eval (post or hold, against the labels) and write its report to
    evals/invoices/outcomes-<set>."""
    from docket.invoices.evaluate import evaluate, write
    from docket.invoices.field_eval import SETS

    if set_name not in SETS:
        raise typer.BadParameter(f"choose one of {', '.join(SETS)}", param_hint="--set")
    json_path, md_path = write(evaluate(set_name))
    typer.echo(f"Wrote {json_path} and {md_path}")
