"""
`flask jobs ...` commands.

    flask jobs collect [--source NAME]...   read the active sources (or those named) now
    flask jobs sources                      list the sources and how their last runs went
    flask jobs add-sample-sources           add a sample of sources (development and staging only)
"""
import click
from flask import current_app
from flask.cli import AppGroup

from app import db
from app.jobs.collect import collect
from app.jobs.collect.fetch import Fetcher
from app.jobs.samples import SAMPLE_SOURCES
from app.jobs.service import JobError
from app.jobs.sources import add_source, health
from app.models.job_source import SOURCE_STATUS, JobSource

jobs_cli = AppGroup("jobs", help="Jobs: collecting adverts and managing where they come from.")


@jobs_cli.command("collect")
@click.option("--source", "names", multiple=True, help="Only this source (by name), even if paused. Repeatable.")
@click.option("--delay", type=float, default=None, help="Seconds between requests to one site (default 5).")
def collect_command(names, delay):
    """Read job adverts from the sources. Run daily by a timer; see docs/deployment.md."""
    fetch = Fetcher(delay=delay) if delay is not None else None
    results = collect(list(names) or None, fetch=fetch)
    if not results:
        click.echo("No sources to read." if not names else "No source has that name.")
        return
    for result in results:
        if result.error:
            click.echo(f"{result.source}: failed. {result.error}")
        else:
            click.echo(f"{result.source}: {result.found} adverts, {result.passed_on} new or changed passed on")
    failed = sum(1 for r in results if r.error)
    click.echo(f"{len(results) - failed} of {len(results)} sources read.")


@jobs_cli.command("sources")
def sources_command():
    """List the sources and how their last runs went."""
    for source in db.session.query(JobSource).order_by(JobSource.name):
        state = health(source).replace("_", " ")
        last = source.last_success_at.strftime("%d %b %H:%M UTC") if source.last_success_at else "never"
        click.echo(f"{source.name} [{source.kind}] {state}; last read {last}"
                   + (f"; {source.last_error}" if source.failures else ""))


def _not_production() -> bool:
    """Development settings, or staging, whose email all goes to the Mailtrap test inbox."""
    return not current_app.config.get("IS_PRODUCTION_CONFIG") or bool(current_app.config.get("MAILTRAP_SANDBOX_INBOX_ID"))


@jobs_cli.command("add-sample-sources")
def add_sample_sources_command():
    """Add a sample of employers to collect from, for development and staging. Refused in production."""
    if not _not_production():
        raise click.ClickException(
            "This looks like production. The sample employers' terms haven't been checked, "
            "so add production's sources from the reviewed list in the admin portal instead.")
    added = 0
    for sample in SAMPLE_SOURCES:
        sample = dict(sample)
        paused = sample.pop("paused", False)
        try:
            source = add_source(sample, added_by="sample")
        except JobError as problem:
            click.echo(f"{sample['name']}: skipped ({problem.message})")
            continue
        if paused:
            source.status = SOURCE_STATUS["PAUSED"]
            source.save()
        added += 1
    click.echo(f"Added {added} sample sources.")
