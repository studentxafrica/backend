"""
`flask jobs ...` commands.

    flask jobs collect [--source NAME]...   read the active sources (or only those named) and,
                                            for all of them, tidy up the live listings
    flask jobs check-adverts                take in AI check answers and send what's waiting
    flask jobs try-models --model M...      compare AI models on a sample of real adverts
    flask jobs sources                      list the sources and how their last runs went
    flask jobs add-sample-sources           add a sample of sources (development and staging only)
    flask jobs demo [--students] [--remove] add (or remove) a presentation set of sample jobs
                                            in every state (development and staging only)
"""
import csv
from datetime import datetime, timezone
from decimal import Decimal

import click
from flask import current_app
from flask.cli import AppGroup

from app import db
from app.jobs.collect import ai, check, collect, upkeep
from app.jobs.collect.fetch import Fetcher
from app.jobs.samples import SAMPLE_SOURCES
from app.jobs.service import JobError, utcnow
from app.jobs.sources import add_source, health
from app.models.job_source import SOURCE_KINDS, SOURCE_STATUS, JobSource

jobs_cli = AppGroup("jobs", help="Jobs: collecting adverts and managing where they come from.")


@jobs_cli.command("collect")
@click.option("--source", "names", multiple=True, help="Only this source (by name), even if paused. Repeatable.")
@click.option("--kind", "kinds", multiple=True, type=click.Choice(sorted(SOURCE_KINDS)),
              help="Only the active sources of this kind, such as feed. Repeatable.")
@click.option("--delay", type=float, default=None, help="Seconds between requests to one site (default 5).")
def collect_command(names, kinds, delay):
    """
    Read job adverts from the sources, then close listings that are no longer
    open and check apply links (not when sources or kinds are named). Run
    daily by a timer, and job feeds more often; see docs/deployment.md.
    """
    fetch = Fetcher(delay=delay) if delay is not None else Fetcher()
    results = collect(list(names) or None, fetch=fetch, kinds=list(kinds) or None)
    if not results:
        click.echo("No source has that name." if names else "No sources to read.")
    for result in results:
        if result.error:
            click.echo(f"{result.source}: failed. {result.error}")
        else:
            taken_down = ""
            if result.taken_down:
                ended = [f"{result.listings_closed} listing{'s' * (result.listings_closed != 1)} closed",
                         f"{result.listings_rejected} rejected before review"]
                taken_down = f", {result.taken_down} taken down ({', '.join(ended)})"
            checking = f" ({result.waiting_for_check} to the AI check first)" if result.waiting_for_check else ""
            click.echo(f"{result.source}: {result.found} advert{'s' * (result.found != 1)}, "
                       f"{result.passed_on} new or changed passed on{checking}{taken_down}")
    if results:
        failed = sum(1 for r in results if r.error)
        click.echo(f"{len(results) - failed} of {len(results)} sources read.")
    if names or kinds:
        return

    summary = upkeep.upkeep(fetch)
    click.echo(f"Closed {summary.past_deadline} past their deadline. "
               f"Sent {summary.undated_sent_back} back for review after 30 days without a deadline.")
    links = f"{summary.links_checked} apply link{'s' * (summary.links_checked != 1)}"
    click.echo(f"Checked {links}: {summary.links_failing} not working, "
               f"{summary.links_sent_back} sent back for review after {upkeep.LINK_FAILURE_DAYS} days.")
    for problem in summary.problems:
        click.echo(problem)


@jobs_cli.command("sources")
def sources_command():
    """List the sources and how their last runs went."""
    for source in db.session.query(JobSource).order_by(JobSource.name):
        state = health(source).replace("_", " ")
        last = source.last_success_at.strftime("%d %b %H:%M UTC") if source.last_success_at else "never"
        click.echo(f"{source.name} [{source.kind}] {state}; last read {last}"
                   + (f"; {source.last_error}" if source.failures else ""))


def _not_production() -> bool:
    return current_app.config.get("ENVIRONMENT") != "production"


@jobs_cli.command("add-sample-sources")
def add_sample_sources_command():
    """Add a sample of employers to collect from, for development and staging. Refused in production."""
    if not _not_production():
        raise click.ClickException(
            "This is production. The sample employers' terms haven't been checked, "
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


@jobs_cli.command("demo")
@click.option("--students", is_flag=True, help="Also add sample students to sign in as. Asks for their password.")
@click.option("--remove", "remove_only", is_flag=True, help="Take the presentation set out, and add nothing.")
def demo_command(students, remove_only):
    """
    Add a presentation set of sample jobs, in every state, replacing the last
    one. For development and staging; refused in production.
    """
    from app.jobs import demo
    if not _not_production():
        raise click.ClickException("This is production. The presentation set is for development and staging.")
    if remove_only:
        removed = demo.remove()
        click.echo(f"Removed {removed['listings']} sample listings, {removed['sources']} sample sources "
                   f"and {removed['students']} sample students.")
        return
    password = None
    if students:
        password = click.prompt("Password for the sample students (at least 8 characters)",
                                hide_input=True, confirmation_prompt=True)
        if len(password) < 8:
            raise click.ClickException("The password needs at least 8 characters.")
    added = demo.add(password)
    listings = ", ".join(f"{count} {status}" for status, count in added["listings"].items())
    click.echo(f"Added sample listings ({listings}), {added['sources']} paused sample sources "
               f"and {added['left_out']} adverts left out by the checks.")
    if added["students"]:
        click.echo("Sample students, all with that password:")
        for spec in demo.STUDENTS:
            click.echo(f"  {spec['email']}")


def _ago(moment: datetime) -> str:
    """ "3 hours 5 minutes ago", for a time in UTC (stored with or without its zone). """
    if moment.tzinfo:
        moment = moment.astimezone(timezone.utc).replace(tzinfo=None)
    minutes = max(0, int((utcnow() - moment).total_seconds() // 60))
    hours, minutes = divmod(minutes, 60)
    parts = [f"{hours} hour{'s' * (hours != 1)}"] if hours else []
    parts.append(f"{minutes} minute{'s' * (minutes != 1)}")
    return " ".join(parts) + " ago"


@jobs_cli.command("check-adverts")
def check_adverts_command():
    """Check collected adverts with the AI service. Run hourly by a timer; see docs/deployment.md."""
    summary = check.run()
    click.echo(f"{summary.listed} listed for review, {summary.dropped} dropped, {summary.sent} sent for checking, "
               f"{summary.waiting} waiting.")
    for batch in summary.unfinished:
        click.echo(f"Still with {batch.service}: {batch.adverts} advert{'s' * (batch.adverts != 1)} sent "
                   f"{_ago(batch.sent_at)}, {batch.answered} answered so far. A batch can take up to a day.")
    for service, (spent, limit) in summary.spending.items():
        click.echo(f"Spent this month with {service}: ${spent:.4f} of ${limit:.2f}.")
    for problem in summary.problems:
        click.echo(problem)


TRIAL_COLUMNS = ["advert", "title", "model", "suitable", "reason", "job_type", "location", "remote", "deadline",
                 "paid", "courses", "years", "asks_for_payment", "summary", "problem", "cost_usd",
                 "right_decision", "details_right", "summary_good", "notes"]


@jobs_cli.command("try-models")
@click.option("--model", "models", multiple=True, required=True,
              help="A model to try, e.g. claude-haiku-5-5 or gpt-6-luna. Repeatable.")
@click.option("--sample", "size", type=int, default=50, show_default=True, help="How many collected adverts.")
@click.option("--effort", default="low", show_default=True, type=click.Choice(["low", "medium", "high"]))
@click.option("--seed", type=int, default=None, help="Pick the same adverts as an earlier trial.")
@click.option("--out", "out_path", type=click.Path(dir_okay=False, writable=True), required=True,
              help="CSV file for the answers, with empty columns for marking them.")
def try_models_command(models, size, effort, seed, out_path):
    """
    Ask each model about the same real adverts, at full price and one at a time,
    and write the answers side by side for marking. Changes no listings, and
    no adverts beyond reading the pages of those collected with only a title;
    the cost counts against this month's limit.
    """
    for model in models:
        if model not in ai.MODELS:
            raise click.ClickException(f"No prices for {model}; known models: {', '.join(ai.MODELS)}")
        key = ai.PROVIDERS[ai.provider_of(model)].key_setting
        if not current_app.config.get(key):
            raise click.ClickException(f"{model} needs {key} to be set.")
    records = check.sample_for_trial(size, seed)
    if not records:
        raise click.ClickException("No collected adverts yet. Run `flask jobs collect` first.")
    check.read_pages(records, Fetcher())
    providers, total = check.make_providers(), Decimal(0)
    with open(out_path, "w", newline="", encoding="utf-8") as out:
        writer = csv.DictWriter(out, TRIAL_COLUMNS)
        writer.writeheader()
        for record in records:
            for model in models:
                service = ai.provider_of(model)
                if check.spent_this_month(service) >= check.limit(service):
                    raise click.ClickException(f"This month's limit for {service} is reached; stopped. "
                                               f"Answers so far are in {out_path}.")
                reading, problem, spent = check.try_model(providers, record, model, effort)
                total += spent
                row = {"advert": record.url, "title": record.title, "model": model, "problem": problem,
                       "cost_usd": f"{spent:.6f}"}
                if reading:
                    row.update(reading.model_dump(mode="json"))
                    row["courses"], row["years"] = "; ".join(reading.courses), " ".join(map(str, reading.years))
                writer.writerow(row)
    click.echo(f"Tried {len(models)} model(s) on {len(records)} adverts for ${total:.4f}. Answers in {out_path}.")
