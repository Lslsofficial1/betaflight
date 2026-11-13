#!/usr/bin/env python3
"""Configure ARM GCC builds and clangd for an ARM Betaflight checkout.

Use Make's own commands, rather than a guessed list of MCU headers and defines.
This script installs no software, changes no board pins, and never flashes a board.
"""

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys


CLANGD_MIN_VERSION = 17
CLANGD_REMOVE_FLAGS = (
    '-Werror', '-Wunsafe-loop-optimizations', '-fuse-linker-plugin',
    '-flto', '-flto=*', '-fno-fat-lto-objects', '-fsingle-precision-constant',
    '-fno-tree-loop-distribute-patterns', '--specs=*',
)


class SetupError(Exception):
    pass


def positive_int(value):
    parsed = int(value)
    if parsed < 1:
        raise argparse.ArgumentTypeError('must be a positive integer')
    return parsed


def parser():
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument('--project-path', default=str(Path(__file__).resolve().parent.parent),
                        help='Betaflight root containing Makefile; relative to current directory')
    compiler = result.add_mutually_exclusive_group()
    compiler.add_argument('--toolchain-path', help='Arm toolchain root containing bin/arm-none-eabi-gcc')
    compiler.add_argument('--compiler', help='GCC executable or command; otherwise search PATH, then tools/')
    result.add_argument('--clangd-path', help='Native clangd executable or command; default clangd on PATH (17+)')
    result.add_argument('--target-mcu', help='Make TARGET; default STM32F405 without a board config')
    result.add_argument('--board-name', help='Make CONFIG (config directory name), not BOARD_NAME text')
    result.add_argument('--config-root', help='Root containing configs/; default src/config, relative to project')
    result.add_argument('--bash-path', help='Windows Git Bash/MSYS2 bash.exe; not WSL bash')
    result.add_argument('--make-command', default='make', help='GNU Make executable as seen by the build shell')
    result.add_argument('--jobs', type=positive_int, default=4, help='Parallel build jobs; default 4')
    result.add_argument('--build-goal', choices=['hex', 'binary', 'elf', 'fwo'], default='hex',
                        help='Requested Make goal; default hex; must exist in this checkout')
    result.add_argument('--debug', choices=['release', 'INFO', 'GDB'], default='release',
                        help='release: normal; INFO: symbols; GDB: debug optimization')
    result.add_argument('--make-arg', action='append', default=[], metavar='NAME=VALUE',
                        help='Extra Make variable; repeat for several (e.g. --make-arg=V=1)')
    result.add_argument('--openocd', help='Optional OpenOCD executable/command; no auto-detection')
    result.add_argument('--openocd-scripts', help='Optional OpenOCD scripts root (-s)')
    result.add_argument('--openocd-interface', default='interface/cmsis-dap.cfg',
                        help='Probe config (-f); default CMSIS-DAP / DAPLink')
    result.add_argument('--openocd-target-cfg', help='MCU config (-f); inferred for STM32 F4/F7/H7/G4')
    result.add_argument('--adapter-speed', type=positive_int, default=1000,
                        help='SWD/JTAG clock in kHz, not SPI clock; default 1000')
    result.add_argument('--gdb', help='Optional ARM GDB executable; otherwise next to GCC')
    result.add_argument('--init-submodules', action='store_true',
                        help='Explicitly run git submodule update --init --recursive (may download)')
    result.add_argument('--refresh-only', action='store_true', help='Only update compile_commands.json')
    result.add_argument('--dry-run', action='store_true', help='Validate prerequisites and print plan; no Make recipes or writes')
    result.add_argument('--force', action='store_true', help='Allow replacement of generated files, with .bak backups')
    return result


def run(command, cwd=None, env=None, input_text=None):
    try:
        result = subprocess.run(command, cwd=cwd, env=env, input=input_text,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                encoding='utf-8', errors='replace', timeout=180)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SetupError('Cannot run {}: {}'.format(command[0], exc)) from exc
    if result.returncode:
        details = (result.stderr + '\n' + result.stdout).strip()
        raise SetupError('Command failed ({}): {}\n{}'.format(
            result.returncode, shlex.join(command), details[-6000:]))
    return result.stdout


def executable(value):
    found = shutil.which(value)
    # Keep the conventional executable name when it is a symlink to gcc-<version>.
    path = Path(found or value).expanduser().absolute()
    if not path.is_file() or (os.name != 'nt' and not os.access(path, os.X_OK)):
        raise SetupError('Executable not found: {}'.format(value))
    return path


def make_safe_path(path):
    # Older Betaflight recipes and GNU Make wildcard lists do not quote paths.
    text = path.as_posix()
    if re.search(r'[\s$#;\'"`&|<>!()\\]', text):
        raise SetupError('Use a path without whitespace or shell/Make metacharacters: {}'.format(path))
    return text


def source_gcc_version(project):
    tools = project / 'mk/tools.mk'
    if not tools.is_file():
        raise SetupError('Missing mk/tools.mk; this tool expects an ARM Betaflight checkout.')
    match = re.search(r'^\s*GCC_REQUIRED_VERSION\s*\?=\s*([0-9.]+)\s*(?:#.*)?$',
                      tools.read_text(encoding='utf-8-sig'), re.MULTILINE)
    if not match:
        raise SetupError('Cannot read GCC_REQUIRED_VERSION from mk/tools.mk; check this firmware version.')
    return match.group(1)


def find_compiler(args, project, required):
    suffix = '.exe' if os.name == 'nt' else ''
    if args.toolchain_path:
        return executable(str(Path(args.toolchain_path).expanduser() / 'bin' / ('arm-none-eabi-gcc' + suffix)))
    if args.compiler:
        return executable(args.compiler)
    candidates = []
    on_path = shutil.which('arm-none-eabi-gcc')
    if on_path:
        candidates.append(Path(on_path))
    candidates.extend(sorted((project / 'tools').glob('*/bin/arm-none-eabi-gcc' + suffix)))
    for candidate in candidates:
        if run([str(candidate), '-dumpversion']).strip() == required:
            return candidate.absolute()
    raise SetupError('No GCC {} found. Install the toolchain required by mk/tools.mk, then use '
                     '--toolchain-path or --compiler. Do not bypass the version check.'.format(required))


def find_clangd(value):
    try:
        clangd = executable(value or 'clangd')
    except SetupError as exc:
        raise SetupError('clangd was not found. Install native clangd and the VS Code clangd extension '
                         'in the same Windows/Linux/WSL environment, then pass --clangd-path if needed.') from exc
    if os.name != 'nt' and clangd.suffix.lower() == '.exe':
        raise SetupError('Use a Linux clangd in Linux/WSL, not a Windows clangd.exe.')
    version = run([str(clangd), '--version'])
    match = re.search(r'\bclangd version\s+([0-9]+(?:\.[0-9]+)*)\b', version)
    if not match:
        raise SetupError('Cannot read clangd version; --clangd-path must select clangd, not clang or GCC.')
    if int(match.group(1).split('.')[0]) < CLANGD_MIN_VERSION:
        raise SetupError('clangd {} is too old; version {}+ is required for native inactive-region dimming '
                         '(older versions mark inactive code as comments).'.format(
            match.group(1), CLANGD_MIN_VERSION))
    return clangd, match.group(1)


def select_target(args, project):
    if not args.board_name:
        if args.config_root:
            raise SetupError('--config-root requires --board-name.')
        return args.target_mcu or 'STM32F405', None
    if not re.fullmatch(r'[A-Za-z0-9_]+', args.board_name):
        raise SetupError('--board-name must be a config directory name, not a path.')
    root = Path(args.config_root or 'src/config').expanduser()
    root = (project / root).resolve() if not root.is_absolute() else root.resolve()
    make_safe_path(root)
    flat = root / 'configs' / args.board_name / 'config.h'
    matches = [flat] if flat.is_file() else sorted((root / 'configs').glob('*/' + args.board_name + '/config.h'))
    if len(matches) != 1:
        raise SetupError('CONFIG {} must resolve to one config.h under {}; found {}. '
                         'For 4.5.x use configs/<BOARD>/config.h.'.format(args.board_name, root, len(matches)))
    header = matches[0]
    if header != flat:
        config_mk = (project / 'mk/config.mk').read_text(encoding='utf-8-sig')
        if 'configs/*/$(CONFIG)/config.h' not in config_mk:
            raise SetupError('This checkout does not accept manufacturer-grouped configs. '
                             'Copy the desired config to User/configs/<BOARD>/config.h and use --config-root User.')
    match = re.search(r'^\s*#define\s+FC_TARGET_MCU\s+([A-Za-z0-9_]+)\b',
                      header.read_text(encoding='utf-8-sig'), re.MULTILINE)
    if not match:
        raise SetupError('{} must contain a literal #define FC_TARGET_MCU <TARGET>.'.format(header))
    mcu = match.group(1)
    if args.target_mcu and args.target_mcu != mcu:
        raise SetupError('--target-mcu {} disagrees with FC_TARGET_MCU {}.'.format(args.target_mcu, mcu))
    return mcu, root


def posix_shell_path(path):
    text = path.as_posix()
    if re.match(r'^[A-Za-z]:/', text):
        return '/' + text[0].lower() + text[2:]
    return text


class BuildShell:
    def __init__(self, project, compiler, make_command, bash_path=None):
        self.project = project
        self.compiler = compiler
        self.make = make_command
        self.env = os.environ.copy()
        self.env['PATH'] = str(compiler.parent) + os.pathsep + self.env.get('PATH', '')
        self.bash = None
        if os.name == 'nt':
            self.bash = executable(bash_path or 'bash.exe')
            platform = run([str(self.bash), '-lc', 'uname -s'], env=self.env).strip()
            if platform.startswith('MSYS'):
                self.env['MSYSTEM'] = 'UCRT64'
                platform = run([str(self.bash), '-lc', 'uname -s'], env=self.env).strip()
            if not platform.startswith('MINGW'):
                raise SetupError('Use Windows Git Bash/MSYS2 bash.exe, not WSL. '
                                 'For WSL run the Linux script inside WSL.')
        elif bash_path:
            raise SetupError('--bash-path is for native Windows only.')

    def command(self, arguments):
        if self.bash:
            script = 'export PATH={}:"$PATH"; cd {} && exec {}'.format(
                shlex.quote(posix_shell_path(self.compiler.parent)),
                shlex.quote(posix_shell_path(self.project)), shlex.join([self.make] + arguments))
            return [str(self.bash), '-lc', script]
        return [self.make] + arguments

    def invoke(self, arguments, input_text=None):
        return run(self.command(arguments), cwd=self.project, env=self.env, input_text=input_text)

    def task(self, label, arguments, default=False):
        command = self.command(arguments)
        task = {'label': label, 'type': 'process', 'command': command[0], 'args': command[1:],
                'options': {'cwd': '${workspaceFolder}', 'env': {'PATH': self.env['PATH']}},
                'problemMatcher': ['$gcc'], 'group': 'build'}
        if self.bash and 'MSYSTEM' in self.env:
            task['options']['env']['MSYSTEM'] = self.env['MSYSTEM']
        if default:
            task['group'] = {'kind': 'build', 'isDefault': True}
        return task


def make_assignments(args, compiler, mcu, root):
    suffix = 'gcc.exe' if os.name == 'nt' else 'gcc'
    assignments = ['ARM_SDK_PREFIX=' + make_safe_path(compiler)[:-len(suffix)]]
    assignments += ['CONFIG=' + args.board_name, 'CONFIG_DIR=' + root.as_posix()] if root else [
        'TARGET=' + mcu, 'CONFIG=']
    assignments.append('DEBUG=' + ('' if args.debug == 'release' else args.debug))
    reserved = {'ARM_SDK_PREFIX', 'GCC_REQUIRED_VERSION', 'TARGET', 'CONFIG', 'CONFIG_DIR',
                'BETAFLIGHT_CONFIG', 'DEBUG', 'MAKE', 'MAKEFLAGS', 'SHELL', 'CROSS_CC', 'CROSS_CXX'}
    for argument in args.make_arg:
        match = re.fullmatch(r'([A-Za-z_][A-Za-z0-9_]*)=([^\r\n]*)', argument)
        if not match or match.group(1) in reserved or re.search(r'[$`;&|<>]', argument):
            raise SetupError('Invalid/reserved --make-arg: {}. Use dedicated options for target/toolchain.'.format(argument))
        assignments.append(argument)
    return assignments


def make_artifacts(shell, assignments):
    # Read artifact names from this checkout using a supplemental Makefile on stdin.
    fragment = '\n.PHONY: __bf_setup_info\n__bf_setup_info:\n\t@echo BF_SETUP_ELF=$(TARGET_ELF)\n\t@echo BF_SETUP_HEX=$(TARGET_HEX)\n'
    output = shell.invoke(['-s', '-f', 'Makefile', '-f', '-'] + assignments + ['__bf_setup_info'], fragment)
    values = dict(re.findall(r'^BF_SETUP_(ELF|HEX)=(.+)$', output, re.MULTILINE))
    if set(values) != {'ELF', 'HEX'} or not all(values.values()):
        raise SetupError('Cannot obtain TARGET_ELF/TARGET_HEX from Make.')
    return values


def native_build_path(value, project, windows=None):
    """Normalize MSYS drive paths for native Windows clangd."""
    if windows is None:
        windows = os.name == 'nt'
    if windows:
        match = re.match(r'^/([A-Za-z])/(.*)$', value)
        if match:
            return match.group(1).upper() + ':/' + match.group(2)
        if re.match(r'^[A-Za-z]:/', value):
            return value
        if value.startswith('/'):
            raise SetupError('Cannot map MSYS-only path {} to Windows. Use a native Windows Arm toolchain.'.format(value))
        relative = value[2:] if value.startswith('./') else value
        return project.as_posix().rstrip('/') + '/' + relative
    return str((project / value).resolve())


def parse_compile_commands(output, project, compiler):
    entries = {}
    output = re.sub(r'\\\r?\n', ' ', output)
    for line in output.splitlines():
        if 'gcc' not in line and 'g++' not in line:
            continue
        try:
            tokens = shlex.split(line, posix=True)
        except ValueError:
            continue
        index = next((i for i, token in enumerate(tokens)
                      if re.search(r'(?:^|/)arm-none-eabi-(gcc|g\+\+)(?:\.exe)?$', token)), None)
        if index is None:
            continue
        arguments = tokens[index:]
        if '-c' not in arguments:
            continue
        sources = [token for token in arguments[1:] if re.search(r'\.(?:c|cc|cpp|cxx)$', token)]
        if len(sources) != 1:
            continue
        source = native_build_path(sources[0], project)
        arguments[0] = compiler.as_posix() if 'gcc' in arguments[0] else compiler.with_name(
            'arm-none-eabi-g++' + ('.exe' if os.name == 'nt' else '')).as_posix()
        converted = [arguments[0]]
        path_next = False
        for token in arguments[1:]:
            if path_next:
                converted.append(native_build_path(token, project))
                path_next = False
            elif token in ('-I', '-isystem', '-iquote', '-include', '-imacros', '-o', '-MF'):
                converted.append(token)
                path_next = True
            elif token.startswith('-I') and len(token) > 2:
                converted.append('-I' + native_build_path(token[2:], project))
            elif token == sources[0]:
                converted.append(source)
            else:
                converted.append(token)
        entries[source] = {'directory': project.as_posix(), 'file': source, 'arguments': converted}
    if not entries:
        raise SetupError('No C/C++ compiler commands found. Build once to generate missing headers/dependencies, '
                         'then retry; this script expects arm-none-eabi-gcc Make recipes.')
    return [entries[key] for key in sorted(entries)]


def clangd_project_config():
    # JSON is a subset of YAML and quotes wildcard flags without YAML ambiguity.
    # Only editor parsing is adjusted: the GCC compilation database stays intact.
    # Infer the cross target from the ARM GCC command/query-driver. An explicit
    # target flag is forwarded to GCC by newer clangd, but GCC rejects -target.
    # build/atomic.h uses Clang Blocks in its __clang__ branch. This flag is
    # only for parsing and never enters the GCC build or links a Blocks runtime.
    lines = ['# Generated for ARM Betaflight code navigation, not firmware compilation.',
             'CompileFlags:', '  Add: ["-fblocks"]', '  Remove:']
    lines.extend('    - ' + json.dumps(flag) for flag in CLANGD_REMOVE_FLAGS)
    return '\n'.join(lines) + '\n'


def clangd_settings(project, compiler, clangd):
    # --query-driver is an execution allowlist. Permit only the selected trusted
    # toolchain, never all executables in the project or arbitrary PATH entries.
    cxx = compiler.with_name('arm-none-eabi-g++' + ('.exe' if compiler.suffix.lower() == '.exe' else ''))
    drivers = [compiler.as_posix(), cxx.as_posix()]
    if any(re.search(r'[,?*\[\]{}]', driver) for driver in drivers):
        raise SetupError('Compiler paths must not contain commas or glob characters for --query-driver.')
    return {
        'clangd.path': clangd.as_posix(),
        'clangd.arguments': [
            '--background-index', '--enable-config', '--header-insertion=never',
            '--compile-commands-dir=' + project.as_posix(),
            '--query-driver=' + ','.join(drivers),
        ],
        # clangd 17+ reports inactive regions separately. Retain the theme's
        # syntax colors and fade those lines instead of coloring them comments.
        'clangd.inactiveRegions.useBackgroundHighlight': False,
        'clangd.inactiveRegions.opacity': 0.55,
        'C_Cpp.intelliSenseEngine': 'disabled',
        'C_Cpp.autocomplete': 'disabled',
        'C_Cpp.errorSquiggles': 'disabled',
        'editor.hover.enabled': True,
        'search.exclude': {'**/obj': True, '**/downloads': True, '**/tools': True},
        'editor.formatOnSave': False,
    }


def debug_files(args, project, compiler, mcu, artifacts):
    if not args.openocd:
        if args.openocd_scripts or args.openocd_target_cfg or args.gdb:
            raise SetupError('OpenOCD/GDB options require --openocd.')
        return [], None
    openocd = executable(args.openocd)
    target = args.openocd_target_cfg
    if not target:
        target = next(('target/' + cfg for prefix, cfg in [
            ('STM32F4', 'stm32f4x.cfg'), ('STM32F7', 'stm32f7x.cfg'),
            ('STM32H7', 'stm32h7x.cfg'), ('STM32G4', 'stm32g4x.cfg')]
            if mcu.startswith(prefix)), None)
    if not target:
        raise SetupError('Cannot infer OpenOCD MCU config; provide --openocd-target-cfg.')
    if '/' not in target and '\\' not in target:
        target = 'target/' + target
    scripts = []
    if args.openocd_scripts:
        script_root = Path(args.openocd_scripts).expanduser().resolve()
        if not script_root.is_dir():
            raise SetupError('OpenOCD scripts directory not found: {}'.format(script_root))
        scripts = ['-s', script_root.as_posix()]
    for value in (args.openocd_interface, target):
        if re.search(r'[\r\n{}]', value):
            raise SetupError('Invalid OpenOCD config filename: {}'.format(value))
    if artifacts is None:
        return [], None
    elf = native_build_path(artifacts['ELF'], project)
    if re.search(r'[{}\r\n]', elf):
        raise SetupError('ELF path cannot be quoted safely for OpenOCD.')
    options = scripts + ['-f', args.openocd_interface, '-c', 'adapter speed ' + str(args.adapter_speed), '-f', target]
    flash = {'label': 'Betaflight: flash (OpenOCD)', 'type': 'process', 'command': openocd.as_posix(),
             'args': options + ['-c', 'program {' + elf + '} verify reset exit'],
             'options': {'cwd': '${workspaceFolder}'}, 'problemMatcher': [],
             'dependsOn': 'Betaflight: build', 'dependsOrder': 'sequence'}
    gdb_name = str(compiler.with_name('arm-none-eabi-gdb' + ('.exe' if os.name == 'nt' else '')))
    try:
        gdb = executable(args.gdb or gdb_name)
    except SetupError:
        if args.gdb:
            raise
        print('[WARN] ARM GDB not found; flash task generated, debug configuration omitted.')
        return [flash], None
    configuration = {'name': 'Betaflight: OpenOCD', 'type': 'cortex-debug', 'request': 'launch',
                     'servertype': 'openocd', 'cwd': '${workspaceFolder}', 'executable': elf,
                     'gdbPath': gdb.as_posix(), 'armToolchainPath': compiler.parent.as_posix(),
                     'serverpath': openocd.as_posix(), 'configFiles': [args.openocd_interface, target],
                     'openOCDPreConfigLaunchCommands': ['adapter speed ' + str(args.adapter_speed)],
                     'runToEntryPoint': 'main', 'preLaunchTask': 'Betaflight: build'}
    if scripts:
        configuration['searchDir'] = [scripts[1]]
    if args.debug == 'release':
        print('[WARN] Release build selected; use --debug INFO or GDB for source-level debugging.')
    return [flash], {'version': '0.2.0', 'configurations': [configuration]}


def check_outputs(paths, force):
    conflicts = [str(path) for path in paths if path.exists()]
    if conflicts and not force:
        raise SetupError('Files already exist; use --dry-run to inspect, then --force to back up and replace:\n' +
                         '\n'.join(conflicts))
    for path in paths:
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise SetupError('Refusing to replace symlink/non-file: {}'.format(path))
        if path.parent.is_symlink():
            raise SetupError('Refusing to write through symlink directory: {}'.format(path.parent))


def write_outputs(outputs, force):
    check_outputs(outputs, force)
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    for path, value in outputs.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            backup = path.with_name(path.name + '.' + stamp + '.bak')
            shutil.copy2(path, backup)
            print('[BACKUP] {}'.format(backup))
        content = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2) + '\n'
        path.write_text(content, encoding='utf-8')
        print('[WRITE] {}'.format(path))


def refresh_arguments(args, project, compiler, mcu, root, shell):
    # Task cwd is the project, not necessarily the cwd used to invoke setup.
    # Store resolved paths so originally relative CLI paths keep their meaning.
    arguments = ['--project-path', project.as_posix(), '--compiler', compiler.as_posix(),
                 '--make-command', args.make_command, '--jobs', str(args.jobs),
                 '--build-goal', args.build_goal, '--debug', args.debug]
    if root:
        arguments += ['--board-name', args.board_name, '--config-root', root.as_posix()]
    else:
        arguments += ['--target-mcu', mcu]
    if shell.bash:
        arguments += ['--bash-path', shell.bash.as_posix()]
    arguments += ['--make-arg=' + value for value in args.make_arg]
    return arguments + ['--refresh-only', '--force']


def main(argv=None):
    args = parser().parse_args(argv)
    project = Path(args.project_path).expanduser().resolve()
    make_safe_path(project)
    if not (project / 'Makefile').is_file():
        raise SetupError('No Makefile in --project-path: {}'.format(project))
    mcu, root = select_target(args, project)
    if not re.fullmatch(r'[A-Za-z0-9_]+', mcu):
        raise SetupError('Invalid --target-mcu.')
    required = source_gcc_version(project)
    compiler = find_compiler(args, project, required)
    if not re.fullmatch(r'arm-none-eabi-gcc(?:\.exe)?', compiler.name):
        raise SetupError('Use an arm-none-eabi-gcc executable, not a host compiler.')
    actual = run([str(compiler), '-dumpversion']).strip()
    if actual != required:
        raise SetupError('GCC mismatch: checkout requires {}, selected compiler is {}.'.format(required, actual))
    editor_settings = None
    if not args.refresh_only:
        clangd, clangd_version = find_clangd(args.clangd_path)
        editor_settings = clangd_settings(project, compiler, clangd)
    shell = BuildShell(project, compiler, args.make_command, args.bash_path)
    assignments = make_assignments(args, compiler, mcu, root)
    if 'GNU Make' not in shell.invoke(['--version']):
        raise SetupError('GNU Make is required.')
    debug_files(args, project, compiler, mcu, None)
    name = args.board_name or mcu
    print('[PROJECT] {}\n[TARGET] {} ({})\n[GCC] {} (required {})'.format(project, name, mcu, actual, required))
    if editor_settings is not None:
        print('[CLANGD] {} ({})'.format(clangd.as_posix(), clangd_version))
    build_args = ['-j' + str(args.jobs)] + assignments + [args.build_goal]
    print('[BUILD] ' + shlex.join(shell.command(build_args)))
    if args.build_goal == 'elf':
        print('[NOTE] The elf goal will be replaced with TARGET_ELF after querying Make.')
    database = project / 'compile_commands.json'
    vscode = project / '.vscode'
    paths = [database] if args.refresh_only else [database, project / '.clangd'] + [
        vscode / filename for filename in ('tasks.json', 'settings.json', 'extensions.json')]
    if args.openocd and not args.refresh_only:
        paths.append(vscode / 'launch.json')
    if args.dry_run:
        print('[DRY RUN] No files changed; Make recipes/submodule commands were not run.')
        for path in paths:
            print('[PLAN] {}{}'.format(path, ' (exists; replacement needs --force)' if path.exists() else ''))
        return 0
    check_outputs(paths, args.force)
    if args.init_submodules:
        run(['git', 'submodule', 'update', '--init', '--recursive'], cwd=project)
    artifacts = make_artifacts(shell, assignments)
    if args.build_goal == 'elf':
        build_args[-1] = artifacts['ELF']
    print('[ELF] {}\n[HEX] {}'.format(artifacts['ELF'], artifacts['HEX']))
    output = shell.invoke(['-n', '-B'] + assignments + ['V=1', 'CCACHE=', artifacts['ELF']])
    entries = parse_compile_commands(output, project, compiler)
    print('[INDEX] {} C/C++ compilation units'.format(len(entries)))
    outputs = {database: entries}
    if not args.refresh_only:
        flash_tasks, launch = debug_files(args, project, compiler, mcu, artifacts)
        tasks = [shell.task('Betaflight: build', build_args, default=True),
                 shell.task('Betaflight: clean selected target', assignments + ['clean'])]
        tasks.append({'label': 'Betaflight: refresh code index', 'type': 'process', 'command': sys.executable,
                      'args': [str(Path(__file__).resolve())] + refresh_arguments(args, project, compiler, mcu, root, shell),
                      'options': {'cwd': '${workspaceFolder}'}, 'problemMatcher': []})
        outputs[vscode / 'tasks.json'] = {'version': '2.0.0', 'tasks': tasks + flash_tasks}
        outputs[project / '.clangd'] = clangd_project_config()
        outputs[vscode / 'settings.json'] = editor_settings
        recommendations = ['llvm-vs-code-extensions.vscode-clangd']
        if launch:
            outputs[vscode / 'launch.json'] = launch
            recommendations.append('marus25.cortex-debug')
        outputs[vscode / 'extensions.json'] = {'recommendations': recommendations}
    write_outputs(outputs, args.force)
    print('[DONE] Open the project root in VS Code. Ctrl+Shift+B builds the selected target.')
    if not args.refresh_only:
        print('[NOTE] Install the clangd VS Code extension in this environment; scripts do not install extensions.')
    print('[NOTE] Rerun full setup after changing version, target, tool paths, or task options; '
          'refresh the index after source-list or Makefile changes.')
    return 0


if __name__ == '__main__':
    if sys.version_info < (3, 8):
        sys.exit('Python 3.8+ is required.')
    try:
        sys.exit(main())
    except SetupError as error:
        print('[ERROR] {}'.format(error), file=sys.stderr)
        sys.exit(1)
