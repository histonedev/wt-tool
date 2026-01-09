#!/usr/bin/env python3
"""
Laravel Git Worktree Manager

A tool to create and manage git worktrees for Laravel projects with
automatic environment setup for Laravel Herd.

Usage:
    wt add <branch> [folder-name]   Create a new worktree
    wt remove <folder-name>         Remove a worktree
    wt list                         List all worktrees
    wt open <folder-name>           Open worktree in PHPStorm

Installation:
    1. Place this script somewhere in your PATH
    2. chmod +x wt.py
    3. Optionally symlink: ln -s /path/to/wt.py /usr/local/bin/wt
"""

__version__ = "1.0.0"

import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional


class Colors:
    RED = '\033[0;31m'
    GREEN = '\033[0;32m'
    YELLOW = '\033[1;33m'
    BLUE = '\033[0;34m'
    CYAN = '\033[0;36m'
    NC = '\033[0m'  # No Color


class Icons:
    CHECK = "✓"
    CROSS = "✗"
    ARROW = "→"
    GEAR = "⚙"


def print_header(message: str):
    print()
    print(f"{Colors.BLUE}{'━' * 60}{Colors.NC}")
    print(f"{Colors.BLUE}  {message}{Colors.NC}")
    print(f"{Colors.BLUE}{'━' * 60}{Colors.NC}")


def print_step(message: str):
    print(f"{Colors.CYAN}{Icons.GEAR} {message}{Colors.NC}")


def print_success(message: str):
    print(f"{Colors.GREEN}{Icons.CHECK} {message}{Colors.NC}")


def print_error(message: str):
    print(f"{Colors.RED}{Icons.CROSS} {message}{Colors.NC}")


def print_warning(message: str):
    print(f"{Colors.YELLOW}! {message}{Colors.NC}")


def print_info(message: str):
    print(f"{Icons.ARROW} {message}")


def run_command(cmd: list, capture_output: bool = False, check: bool = True, quiet: bool = False) -> Optional[subprocess.CompletedProcess]:
    """Run a shell command. Returns None if quiet=True and command fails."""
    try:
        if quiet or capture_output:
            return subprocess.run(cmd, capture_output=True, text=True, check=check)
        else:
            return subprocess.run(cmd, check=check)
    except subprocess.CalledProcessError:
        if not quiet:
            raise
        return None


def get_git_root() -> Optional[Path]:
    """Get the root directory of the git repository."""
    try:
        result = subprocess.run(
            ['git', 'rev-parse', '--show-toplevel'],
            capture_output=True, text=True, check=True
        )
        return Path(result.stdout.strip())
    except subprocess.CalledProcessError:
        return None


def is_laravel_project(path: Path) -> bool:
    """Check if the path is a Laravel project."""
    return (path / 'artisan').exists()


def get_project_name(git_root: Path) -> str:
    """Get the project name from the git root."""
    return git_root.name


def make_db_name(folder_name: str) -> str:
    """Convert folder name to valid database name."""
    # Replace common separators with underscores
    name = folder_name.replace('-', '_').replace('.', '_').replace(' ', '_')
    # Remove any characters that aren't alphanumeric or underscore
    name = re.sub(r'[^a-zA-Z0-9_]', '', name)
    # Ensure it doesn't start with a number
    if name and name[0].isdigit():
        name = '_' + name
    return name.lower()


def get_db_driver(env_path: Path) -> str:
    """Detect database driver from .env file."""
    if not env_path.exists():
        return 'mysql'  # Default

    content = env_path.read_text()
    for line in content.splitlines():
        if line.startswith('DB_CONNECTION='):
            driver = line.split('=', 1)[1].strip().strip('"\'')
            return driver
    return 'mysql'


def get_db_name_from_env(env_path: Path) -> Optional[str]:
    """Get database name from .env file."""
    if not env_path.exists():
        return None

    content = env_path.read_text()
    for line in content.splitlines():
        if line.startswith('DB_DATABASE='):
            return line.split('=', 1)[1].strip().strip('"\'')
    return None


def copy_database(source_db_name: str, target_db_name: str, db_driver: str, source_path: Path, target_path: Path) -> bool:
    """Copy database from source to target."""
    if db_driver == 'sqlite':
        source_sqlite = source_path / 'database' / 'database.sqlite'
        target_sqlite = target_path / 'database' / 'database.sqlite'

        if not source_sqlite.exists():
            print_warning("Source SQLite database not found, creating empty one")
            try:
                target_sqlite.parent.mkdir(parents=True, exist_ok=True)
                target_sqlite.touch()
                return True
            except Exception:
                return False

        try:
            target_sqlite.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source_sqlite, target_sqlite)
            print_success(f"SQLite database copied: {target_sqlite.name}")
            return True
        except Exception as e:
            print_warning(f"Could not copy SQLite database: {e}")
            return False
    else:
        # MySQL/MariaDB - use mysqldump to copy
        if not shutil.which('mysql') or not shutil.which('mysqldump'):
            print_warning("MySQL CLI tools not found - copy database manually")
            return False

        try:
            # Create the target database
            run_command(
                ['mysql', '-u', 'root', '-e', f'CREATE DATABASE IF NOT EXISTS `{target_db_name}`'],
                quiet=True
            )

            # Dump source and import to target
            dump_result = subprocess.run(
                ['mysqldump', '-u', 'root', source_db_name],
                capture_output=True, text=True, check=True
            )

            if dump_result.stdout.strip():
                subprocess.run(
                    ['mysql', '-u', 'root', target_db_name],
                    input=dump_result.stdout, text=True, check=True
                )
                print_success(f"MySQL database copied: {source_db_name} → {target_db_name}")
            else:
                print_success(f"MySQL database '{target_db_name}' created (source was empty)")

            return True
        except subprocess.CalledProcessError as e:
            print_warning(f"Could not copy MySQL database: {e}")
            # Try to at least create empty database
            try:
                run_command(
                    ['mysql', '-u', 'root', '-e', f'CREATE DATABASE IF NOT EXISTS `{target_db_name}`'],
                    quiet=True
                )
                print_warning(f"Created empty database '{target_db_name}' instead")
                return True
            except Exception:
                return False


def drop_database(db_name: str, db_driver: str, worktree_path: Path) -> bool:
    """Drop database based on driver type."""
    if db_driver == 'sqlite':
        sqlite_path = worktree_path / 'database' / 'database.sqlite'
        if sqlite_path.exists():
            try:
                sqlite_path.unlink()
                print_success(f"SQLite database deleted: {sqlite_path.name}")
                return True
            except Exception:
                print_warning("Could not delete SQLite database")
                return False
        else:
            print_info("SQLite database file not found")
            return True
    else:
        # MySQL/MariaDB
        if shutil.which('mysql'):
            try:
                run_command(
                    ['mysql', '-u', 'root', '-e', f'DROP DATABASE IF EXISTS `{db_name}`'],
                    quiet=True
                )
                print_success(f"MySQL database '{db_name}' dropped")
                return True
            except Exception:
                print_warning("Could not drop MySQL database")
                return False
        else:
            print_warning(f"MySQL CLI not found - drop database manually: {db_name}")
            return False


def branch_exists(branch: str) -> bool:
    """Check if a branch exists locally or on origin."""
    # Check local
    result = subprocess.run(
        ['git', 'show-ref', '--verify', '--quiet', f'refs/heads/{branch}'],
        capture_output=True
    )
    if result.returncode == 0:
        return True

    # Check remote
    result = subprocess.run(
        ['git', 'show-ref', '--verify', '--quiet', f'refs/remotes/origin/{branch}'],
        capture_output=True
    )
    return result.returncode == 0


def confirm(message: str, default: bool = False) -> bool:
    """Ask for user confirmation."""
    suffix = " (Y/n) " if default else " (y/N) "
    response = input(message + suffix).strip().lower()
    if not response:
        return default
    return response in ('y', 'yes')


class WorktreeManager:
    def __init__(self):
        self.git_root = get_git_root()
        if not self.git_root:
            print_error("Not a git repository")
            sys.exit(1)

        self.project_name = get_project_name(self.git_root)
        self.parent_dir = self.git_root.parent

    def cmd_add(self, branch: str, folder_name: Optional[str] = None, create_branch: bool = False, setup_db: bool = False, generate_key: bool = False):
        """Create a new worktree."""
        if not is_laravel_project(self.git_root):
            print_warning("This doesn't appear to be a Laravel project (no artisan file)")
            if not confirm("Continue anyway?"):
                sys.exit(1)

        # Generate folder name if not provided
        if not folder_name:
            # Convert branch name to folder name (feature/foo-bar → foo-bar)
            simplified = branch.split('/')[-1].lower()
            folder_name = f"{self.project_name}-{simplified}"

        worktree_path = self.parent_dir / folder_name
        site_url = f"{folder_name}.test"
        db_name = make_db_name(folder_name)

        print_header(f"Creating Worktree: {folder_name}")
        print()
        print_info(f"Project:    {self.project_name}")
        print_info(f"Branch:     {branch}")
        print_info(f"Path:       {worktree_path}")
        print_info(f"URL:        http://{site_url}")
        if setup_db:
            print_info(f"Database:   {db_name}")
        print()

        # Check if worktree already exists
        if worktree_path.exists():
            print_error(f"Directory already exists: {worktree_path}")
            sys.exit(1)

        # Create worktree
        print_step("Creating git worktree...")
        try:
            if create_branch:
                run_command(['git', 'worktree', 'add', '-b', branch, str(worktree_path)])
            else:
                if not branch_exists(branch):
                    print_error(f"Branch '{branch}' not found locally or on origin")
                    print_info(f"Use 'wt add -b {branch}' to create a new branch")
                    sys.exit(1)
                run_command(['git', 'worktree', 'add', str(worktree_path), branch])
            print_success("Worktree created")
        except subprocess.CalledProcessError as e:
            print_error(f"Failed to create worktree: {e}")
            sys.exit(1)

        # Change to worktree directory
        os.chdir(worktree_path)

        # Copy and configure .env file
        print_step("Setting up environment...")
        env_source = self.git_root / '.env'
        env_dest = worktree_path / '.env'

        if env_source.exists():
            # Read and modify .env content
            env_content = env_source.read_text()
            env_content = re.sub(r'APP_URL=.*', f'APP_URL=http://{site_url}', env_content)
            env_content = re.sub(r'DB_DATABASE=.*', f'DB_DATABASE={db_name}', env_content)
            env_dest.write_text(env_content)
            print_success("Environment configured")
        else:
            print_warning("No .env file found in main project")

        # Install composer dependencies
        print_step("Installing Composer dependencies...")
        try:
            run_command(['composer', 'install', '--quiet'], quiet=True)
            print_success("Composer dependencies installed")
        except Exception:
            print_warning("Composer install failed - you may need to run it manually")

        # Install npm dependencies if package.json exists
        if (worktree_path / 'package.json').exists():
            print_step("Installing NPM dependencies...")
            try:
                run_command(['npm', 'install', '--silent'], quiet=True)
                print_success("NPM dependencies installed")
            except Exception:
                print_warning("NPM install failed - you may need to run it manually")

        # Generate app key if requested
        if generate_key and env_dest.exists():
            print_step("Generating application key...")
            try:
                run_command(['php', 'artisan', 'key:generate', '--quiet'], quiet=True)
                print_success("Application key generated")
            except Exception:
                print_warning("Could not generate app key")

        # Detect database driver
        db_driver = get_db_driver(env_dest)

        # Copy database from source (only if --db flag is passed)
        if setup_db:
            source_db_name = get_db_name_from_env(self.git_root / '.env') or make_db_name(self.project_name)
            print_step(f"Copying database ({db_driver})...")
            copy_database(source_db_name, db_name, db_driver, self.git_root, worktree_path)

        # Final summary
        print()
        print_header("Worktree Ready!")
        print()
        print(f"  {Colors.GREEN}Path:{Colors.NC}      {worktree_path}")
        print(f"  {Colors.GREEN}URL:{Colors.NC}       http://{site_url}")
        if setup_db:
            print(f"  {Colors.GREEN}Database:{Colors.NC}  {db_name}")
        print()
        print(f"  {Colors.CYAN}Commands:{Colors.NC}")
        print(f"    cd {worktree_path}")
        print(f"    wt open {folder_name}")
        print(f"    wt remove {folder_name}")
        print()

    def cmd_remove(self, folder_name: str, drop_db: bool = False):
        """Remove a worktree."""
        worktree_path = self.parent_dir / folder_name

        # Handle absolute paths
        if folder_name.startswith('/'):
            worktree_path = Path(folder_name)
            folder_name = worktree_path.name

        db_name = make_db_name(folder_name)

        if not worktree_path.exists():
            print_error(f"Worktree not found: {worktree_path}")
            print()
            print("Available worktrees:")
            run_command(['git', 'worktree', 'list'])
            sys.exit(1)

        # Detect database driver BEFORE removing (need to read .env)
        env_path = worktree_path / '.env'
        db_driver = get_db_driver(env_path)

        print_header(f"Removing Worktree: {folder_name}")
        print()

        # Confirm removal
        print_warning("This will remove:")
        print(f"  - Directory: {worktree_path}")
        if drop_db:
            print(f"  - Database:  {db_name} ({db_driver})")
        print()

        if not confirm("Are you sure?"):
            print_info("Cancelled")
            return

        # Drop database BEFORE removing worktree (for SQLite, we need the path)
        if drop_db:
            print_step(f"Dropping database ({db_driver})...")
            drop_database(db_name, db_driver, worktree_path)

        # Remove worktree
        print_step("Removing git worktree...")
        try:
            run_command(['git', 'worktree', 'remove', str(worktree_path), '--force'], quiet=True)
        except Exception:
            # Fallback to manual removal
            shutil.rmtree(worktree_path, ignore_errors=True)
        print_success("Worktree removed")

        # Prune worktrees
        run_command(['git', 'worktree', 'prune'], quiet=True)

        print()
        print_success("Cleanup complete!")
        print()

    def cmd_list(self):
        """List all worktrees."""
        result = subprocess.run(['git', 'worktree', 'list'], capture_output=True, text=True)
        print_header("Git Worktrees")
        print()
        print(result.stdout)
        print()

    def cmd_open(self, folder_name: str):
        """Open worktree in PHPStorm."""
        worktree_path = self.parent_dir / folder_name

        if not worktree_path.exists():
            print_error(f"Directory not found: {worktree_path}")
            sys.exit(1)

        print_step("Opening in PHPStorm...")

        # Try different ways to open PHPStorm
        if shutil.which('pstorm'):
            run_command(['pstorm', str(worktree_path)])
        elif Path('/Applications/PhpStorm.app').exists():
            run_command(['open', '-a', 'PhpStorm', str(worktree_path)])
        elif shutil.which('phpstorm'):
            run_command(['phpstorm', str(worktree_path)])
        else:
            print_error("PHPStorm not found")
            print_info(f"You can open manually: {worktree_path}")
            sys.exit(1)

        print_success(f"Opened {folder_name} in PHPStorm")


def main():
    parser = argparse.ArgumentParser(
        description='Laravel Git Worktree Manager',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  wt add feature/payments              Create worktree
  wt add --db feature/payments         Create worktree with database copy
  wt add --key feature/payments        Create worktree with new APP_KEY
  wt add -b --db hotfix/urgent         Create new branch + copy database
  wt remove project-payments           Remove worktree only
  wt remove --db project-payments      Remove worktree + drop database
  wt open project-payments             Open in PHPStorm

Notes:
  - Run from within a Laravel project directory
  - Worktrees are created in the parent directory
  - URLs follow Herd convention: <folder-name>.test
  - Supports both MySQL and SQLite (auto-detected from .env)
        """
    )
    parser.add_argument('-v', '--version', action='version', version=f'%(prog)s {__version__}')

    subparsers = parser.add_subparsers(dest='command', help='Available commands')

    # Add command
    add_parser = subparsers.add_parser('add', help='Create a new worktree')
    add_parser.add_argument('-b', '--create-branch', action='store_true',
                           help='Create a new branch')
    add_parser.add_argument('--db', action='store_true',
                           help='Copy database from source project (MySQL/SQLite)')
    add_parser.add_argument('--key', action='store_true',
                           help='Generate a new APP_KEY for this worktree')
    add_parser.add_argument('branch', help='Branch name')
    add_parser.add_argument('folder', nargs='?', help='Folder name (optional)')

    # Remove command
    remove_parser = subparsers.add_parser('remove', aliases=['rm'], help='Remove a worktree')
    remove_parser.add_argument('--db', action='store_true',
                              help='Also drop the database')
    remove_parser.add_argument('folder', help='Folder name to remove')

    # List command
    subparsers.add_parser('list', aliases=['ls'], help='List all worktrees')

    # Open command
    open_parser = subparsers.add_parser('open', help='Open worktree in PHPStorm')
    open_parser.add_argument('folder', help='Folder name to open')

    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        sys.exit(0)

    manager = WorktreeManager()

    if args.command == 'add':
        manager.cmd_add(args.branch, args.folder, args.create_branch, args.db, args.key)
    elif args.command in ('remove', 'rm'):
        manager.cmd_remove(args.folder, args.db)
    elif args.command in ('list', 'ls'):
        manager.cmd_list()
    elif args.command == 'open':
        manager.cmd_open(args.folder)


if __name__ == '__main__':
    main()
