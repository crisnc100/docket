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
