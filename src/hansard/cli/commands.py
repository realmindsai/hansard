"""
CLI commands for hansard processing.
"""
import click
from pathlib import Path
from ..core.config import Config
from ..parsers.base_parser import HansardParser
from ..cli.batch_processor import BatchProcessor
from ..cli.analyzers import PerformanceAnalyzer, FileListAnalyzer


@click.group()
@click.version_option()
def cli():
    """Hansard parliamentary document processing toolkit."""
    pass


@cli.command()
@click.argument('files', nargs=-1, required=True, type=click.Path(exists=True))
@click.option('--db', default='parliament.db', help='Database file path')
@click.option('--hybrid/--no-hybrid', default=True, help='Use hybrid rule+LLM approach')
@click.option('--force', is_flag=True, help='Force reprocessing of already processed files')
@click.option('--batch-size', default=50, help='Number of files to process in each batch')
def process(files, db, hybrid, force, batch_size):
    """Process hansard JSON files into database."""
    config = Config(
        db_path=db,
        use_hybrid=hybrid,
        force_reprocess=force,
        batch_size=batch_size
    )
    config.validate()
    
    file_paths = [str(Path(f).resolve()) for f in files]
    processor = BatchProcessor(config)
    
    success_count, failure_count, total_records = processor.process_files(file_paths)
    
    click.echo(f"\nProcessing complete!")
    click.echo(f"Successfully processed: {success_count} files")
    click.echo(f"Total records: {total_records}")
    if failure_count > 0:
        click.echo(f"Failed to process: {failure_count} files")


@cli.command()
@click.option('--db', default='parliament.db', help='Database file path')
def analyze(db):
    """Analyze processing performance and decision statistics."""
    config = Config(db_path=db)
    analyzer = PerformanceAnalyzer(config)
    analyzer.run_analysis()


@cli.command('list-files')
@click.option('--db', default='parliament.db', help='Database file path')
def list_files(db):
    """List processed files and their statistics."""
    config = Config(db_path=db)
    analyzer = FileListAnalyzer(config)
    analyzer.show_processed_files()


@cli.command()
@click.argument('json_dir', type=click.Path(exists=True, file_okay=False))
@click.option('--db', default='parliament.db', help='Database file path')
@click.option('--hybrid/--no-hybrid', default=True, help='Use hybrid rule+LLM approach')
@click.option('--force', is_flag=True, help='Force reprocessing of already processed files')
@click.option('--batch-size', default=50, help='Number of files to process in each batch')
@click.option('--max-files', type=int, help='Maximum number of files to process (for testing)')
def batch(json_dir, db, hybrid, force, batch_size, max_files):
    """Process all JSON files in a directory."""
    config = Config(
        db_path=db,
        use_hybrid=hybrid,
        force_reprocess=force,
        batch_size=batch_size
    )
    config.validate()
    
    processor = BatchProcessor(config)
    success_count, failure_count, total_records = processor.process_directory(
        json_dir, max_files
    )
    
    click.echo(f"\nBatch processing complete!")
    click.echo(f"Successfully processed: {success_count} files")
    click.echo(f"Total records: {total_records}")
    if failure_count > 0:
        click.echo(f"Failed to process: {failure_count} files")


@cli.command()
@click.option('--db', default='parliament_hansard.db', help='Database file path')
@click.option('--host', default='127.0.0.1', help='Host to bind to')
@click.option('--port', default=8000, help='Port to listen on')
def serve(db, host, port):
    """Start the Hansard web browser."""
    try:
        import uvicorn
        from hansard.web.app import create_app
    except ImportError:
        click.echo("Web dependencies missing. Run: uv pip install 'hansard[web]'", err=True)
        raise SystemExit(1)

    db_path = str(Path(db).resolve())
    click.echo(f"Hansard browser at http://{host}:{port}")
    click.echo(f"Database: {db_path}")
    app = create_app(db_path)
    uvicorn.run(app, host=host, port=port)


if __name__ == '__main__':
    cli()