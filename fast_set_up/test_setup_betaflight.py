"""Run with: python3 -m unittest discover -s fast_set_up -p 'test_*.py' -v."""

import contextlib
import io
import json
from pathlib import Path, PureWindowsPath
import shutil
import tempfile
import unittest
from unittest.mock import patch

import setup_betaflight as setup


class SetupTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='bf-setup-test-')
        self.addCleanup(self.temporary.cleanup)
        self.project = Path(self.temporary.name)
        self.write('mk/tools.mk', 'GCC_REQUIRED_VERSION ?= 10.3.1\n')
        self.write('mk/config.mk', 'CONFIG_FILE = $(CONFIG_DIR)/configs/$(CONFIG)/config.h\n')

    def write(self, relative, text):
        path = self.project / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
        return path

    def test_version_is_read_from_checkout(self):
        self.assertEqual(setup.source_gcc_version(self.project), '10.3.1')
        self.write('mk/tools.mk', '# comment\nGCC_REQUIRED_VERSION ?= 13.3.1 # mainline\n')
        self.assertEqual(setup.source_gcc_version(self.project), '13.3.1')

    def test_missing_version_is_an_error(self):
        self.write('mk/tools.mk', '# no version\n')
        with self.assertRaises(setup.SetupError):
            setup.source_gcc_version(self.project)

    def test_platform_default_and_config_root_requires_board(self):
        self.assertEqual(setup.select_target(setup.parser().parse_args([]), self.project), ('STM32F405', None))
        with self.assertRaises(setup.SetupError):
            setup.select_target(setup.parser().parse_args(['--config-root', 'User']), self.project)

    def test_flat_custom_config_derives_mcu(self):
        self.write('User/configs/CUSTOM/config.h', '#define FC_TARGET_MCU STM32H743\n')
        args = setup.parser().parse_args(['--board-name', 'CUSTOM', '--config-root', 'User'])
        self.assertEqual(setup.select_target(args, self.project), ('STM32H743', self.project / 'User'))

    def test_mcu_mismatch_is_rejected(self):
        self.write('User/configs/CUSTOM/config.h', '#define FC_TARGET_MCU STM32H743\n')
        args = setup.parser().parse_args(['--board-name', 'CUSTOM', '--config-root', 'User',
                                         '--target-mcu', 'STM32F405'])
        with self.assertRaisesRegex(setup.SetupError, 'disagrees'):
            setup.select_target(args, self.project)

    def test_grouped_config_is_rejected_on_45_and_accepted_on_newer_source(self):
        self.write('src/config/configs/MICO/BOARD/config.h', '#define FC_TARGET_MCU STM32H743\n')
        args = setup.parser().parse_args(['--board-name', 'BOARD'])
        with self.assertRaisesRegex(setup.SetupError, 'manufacturer-grouped'):
            setup.select_target(args, self.project)
        self.write('mk/config.mk', 'CONFIG_MATCHES = $(wildcard $(CONFIG_DIR)/configs/*/$(CONFIG)/config.h)\n')
        self.assertEqual(setup.select_target(args, self.project)[0], 'STM32H743')

    def test_ambiguous_grouped_config_is_rejected(self):
        for manufacturer in ('A', 'B'):
            self.write('src/config/configs/' + manufacturer + '/BOARD/config.h', '#define FC_TARGET_MCU STM32F405\n')
        with self.assertRaisesRegex(setup.SetupError, 'found 2'):
            setup.select_target(setup.parser().parse_args(['--board-name', 'BOARD']), self.project)

    def test_config_does_not_override_make_derived_target(self):
        args = setup.parser().parse_args(['--board-name', 'CUSTOM', '--config-root', 'User'])
        values = setup.make_assignments(args, Path('/opt/arm/bin/arm-none-eabi-gcc'),
                                        'STM32F405', self.project / 'User')
        self.assertIn('CONFIG=CUSTOM', values)
        self.assertFalse(any(value.startswith('TARGET=') for value in values))
        self.assertIn('DEBUG=', values)

    def test_reserved_and_shell_make_args_are_rejected(self):
        for value in ('GCC_REQUIRED_VERSION=99', 'TARGET=STM32H743', 'OPTIONS=$(shell bad)',
                      'EXTRA_FLAGS=; bad', 'OPTIONS=x|bad'):
            args = setup.parser().parse_args(['--make-arg=' + value])
            with self.subTest(value=value), self.assertRaises(setup.SetupError):
                setup.make_assignments(args, Path('/opt/arm/bin/arm-none-eabi-gcc'), 'STM32F405', None)

    def test_paths_with_whitespace_are_rejected(self):
        with self.assertRaises(setup.SetupError):
            setup.make_safe_path(Path('/opt/Arm GCC/bin/arm-none-eabi-gcc'))

    def test_compile_commands_preserve_shell_quoted_defines(self):
        compiler = Path('/opt/arm/bin/arm-none-eabi-gcc')
        output = 'echo "%% source" && ccache arm-none-eabi-gcc -c -o obj/a.o ' + (
            '-I./src/main -I User/configs/BOARD -DSTM32F405 -DUSE_CONFIG '
            '-D\'__TARGET__=\\"STM32F405\\"\' -mthumb -mcpu=cortex-m4 -std=gnu17 ./src/main/a.c\n')
        entries = setup.parse_compile_commands(output, self.project, compiler)
        self.assertEqual(len(entries), 1)
        self.assertIn('-D__TARGET__=\\"STM32F405\\"', entries[0]['arguments'])
        self.assertEqual(entries[0]['arguments'][0], compiler.as_posix())
        arguments = entries[0]['arguments']
        self.assertIn('-DUSE_CONFIG', arguments)
        include = (self.project / 'User/configs/BOARD').as_posix()
        self.assertIn(include, arguments)
        self.assertEqual(arguments[arguments.index(include) - 1], '-I')
        self.assertIn('-std=gnu17', arguments)

    def test_clangd_settings_use_only_selected_gcc_drivers(self):
        compiler = Path('/opt/arm/bin/arm-none-eabi-gcc')
        settings = setup.clangd_settings(self.project, compiler, Path('/usr/bin/clangd-18'))
        self.assertEqual(settings['clangd.path'], '/usr/bin/clangd-18')
        self.assertIn('--compile-commands-dir=' + self.project.as_posix(), settings['clangd.arguments'])
        self.assertIn('--query-driver=/opt/arm/bin/arm-none-eabi-gcc,/opt/arm/bin/arm-none-eabi-g++',
                      settings['clangd.arguments'])
        self.assertIn('--enable-config', settings['clangd.arguments'])
        self.assertIn('--background-index', settings['clangd.arguments'])
        self.assertEqual(settings['C_Cpp.intelliSenseEngine'], 'disabled')
        self.assertEqual(settings['C_Cpp.autocomplete'], 'disabled')
        self.assertEqual(settings['C_Cpp.errorSquiggles'], 'disabled')
        self.assertTrue(settings['editor.hover.enabled'])

    def test_windows_clangd_paths_use_forward_slashes_and_allow_binary_spaces(self):
        settings = setup.clangd_settings(PureWindowsPath('D:/projects/betaflight'),
                                        PureWindowsPath('D:/arm/bin/arm-none-eabi-gcc.exe'),
                                        PureWindowsPath('C:/Program Files/LLVM/bin/clangd.exe'))
        self.assertEqual(settings['clangd.path'], 'C:/Program Files/LLVM/bin/clangd.exe')
        self.assertIn('--query-driver=D:/arm/bin/arm-none-eabi-gcc.exe,D:/arm/bin/arm-none-eabi-g++.exe',
                      settings['clangd.arguments'])
        self.assertIn('--compile-commands-dir=D:/projects/betaflight', settings['clangd.arguments'])

    def test_inactive_regions_keep_theme_colors_and_use_native_opacity(self):
        settings = setup.clangd_settings(self.project, Path('/opt/arm/bin/arm-none-eabi-gcc'),
                                        Path('/usr/bin/clangd-18'))
        self.assertFalse(settings['clangd.inactiveRegions.useBackgroundHighlight'])
        self.assertEqual(settings['clangd.inactiveRegions.opacity'], 0.55)
        self.assertNotIn('editor.semanticTokenColorCustomizations', settings)
        self.assertNotIn('editor.tokenColorCustomizations', settings)
        self.assertNotIn('workbench.colorCustomizations', settings)

    def test_query_driver_rejects_globs_and_commas(self):
        for directory in ('arm,other', 'arm*', 'arm?', 'arm[1]', 'arm{1}'):
            with self.subTest(directory=directory), self.assertRaisesRegex(setup.SetupError, 'glob'):
                setup.clangd_settings(self.project, Path('/opt') / directory / 'arm-none-eabi-gcc',
                                      Path('/usr/bin/clangd'))

    def test_clangd_version_and_minimum(self):
        binary = Path('/usr/bin/clangd-18')
        for banner, expected in (('clangd version 18.1.8\n', '18.1.8'),
                                 ('Ubuntu clangd version 17.0.6\n', '17.0.6')):
            with self.subTest(banner=banner), patch.object(setup, 'executable', return_value=binary), \
                    patch.object(setup, 'run', return_value=banner):
                self.assertEqual(setup.find_clangd(str(binary)), (binary, expected))
        for banner in ('clangd version 11.0.0\n', 'clangd version 14.0.0\n',
                       'clangd version 16.0.6\n', 'clang version 18.1.8\n'):
            with self.subTest(banner=banner), patch.object(setup, 'executable', return_value=binary), \
                    patch.object(setup, 'run', return_value=banner), self.assertRaises(setup.SetupError):
                setup.find_clangd(str(binary))

    def test_old_clangd_error_explains_comment_coloring(self):
        with patch.object(setup, 'executable', return_value=Path('/usr/bin/clangd-14')), \
                patch.object(setup, 'run', return_value='clangd version 14.0.0\n'), \
                self.assertRaisesRegex(setup.SetupError, 'inactive.*comments'):
            setup.find_clangd('clangd-14')

    def test_missing_clangd_has_installation_guidance(self):
        with patch.object(setup, 'executable', side_effect=setup.SetupError('missing')), \
                self.assertRaisesRegex(setup.SetupError, 'same Windows/Linux/WSL'):
            setup.find_clangd(None)

    @unittest.skipIf(__import__('os').name == 'nt', 'Linux/WSL path check')
    def test_linux_rejects_windows_clangd(self):
        with patch.object(setup, 'executable', return_value=Path('/mnt/c/LLVM/clangd.exe')), \
                self.assertRaisesRegex(setup.SetupError, 'Linux clangd'):
            setup.find_clangd('/mnt/c/LLVM/clangd.exe')

    def test_clangd_adjustments_do_not_change_gcc_commands(self):
        entries = setup.parse_compile_commands(
            'arm-none-eabi-gcc -c -fuse-linker-plugin -flto -fsingle-precision-constant '
            '-mcpu=cortex-m7 -DUSE_CONFIG -I./src/main ./src/main/a.c',
            self.project, Path('/opt/arm/bin/arm-none-eabi-gcc'))
        before = json.dumps(entries)
        config = setup.clangd_project_config()
        self.assertTrue(config.startswith('# Generated'))
        self.assertIn('Add: ["-fblocks"]', config)
        self.assertNotIn('--target=', config)
        self.assertNotIn('-fblocks', entries[0]['arguments'])
        for flag in ('-flto', '-fuse-linker-plugin', '-fsingle-precision-constant'):
            self.assertIn(flag, entries[0]['arguments'])
            self.assertIn(json.dumps(flag), config)
        self.assertEqual(before, json.dumps(entries))
        self.assertNotIn('"-I"', config)
        self.assertNotIn('"-D*"', config)

    def test_multiline_commands_and_non_compile_commands(self):
        output = ('arm-none-eabi-gcc -c \\\n -I./src/main ./src/main/a.c\n'
                  'arm-none-eabi-gcc -o firmware.elf obj/a.o\n'
                  'arm-none-eabi-gcc -c startup.s\n')
        self.assertEqual(len(setup.parse_compile_commands(output, self.project,
                                                        Path('/opt/arm/bin/arm-none-eabi-gcc'))), 1)

    def test_empty_index_is_an_error(self):
        with self.assertRaises(setup.SetupError):
            setup.parse_compile_commands('nothing to do', self.project, Path('/usr/bin/arm-none-eabi-gcc'))

    def test_windows_drive_paths_are_normalized(self):
        project = PureWindowsPath('D:/projects/betaflight')
        self.assertEqual(setup.native_build_path('/c/arm/include', project, windows=True), 'C:/arm/include')
        self.assertEqual(setup.native_build_path('./src/main/a.c', project, windows=True),
                         'D:/projects/betaflight/src/main/a.c')
        with self.assertRaises(setup.SetupError):
            setup.native_build_path('/usr/include', project, windows=True)

    def test_windows_compile_commands_match_query_driver_paths(self):
        project = PureWindowsPath('D:/projects/betaflight')
        compiler = PureWindowsPath('D:/arm/bin/arm-none-eabi-gcc.exe')
        output = ('/d/arm/bin/arm-none-eabi-gcc.exe -c -I./src/main ./src/main/a.c\n'
                  '/d/arm/bin/arm-none-eabi-g++.exe -c -I./src/main ./src/main/b.cc\n')
        with patch.object(setup.os, 'name', 'nt'):
            entries = setup.parse_compile_commands(output, project, compiler)
        settings = setup.clangd_settings(project, compiler, PureWindowsPath('D:/clangd/bin/clangd.exe'))
        drivers = next(argument.split('=', 1)[1].split(',') for argument in settings['clangd.arguments']
                       if argument.startswith('--query-driver='))
        self.assertEqual(len(entries), 2)
        for entry in entries:
            self.assertIn(entry['arguments'][0], drivers)
            self.assertNotIn('\\', entry['arguments'][0])
            self.assertTrue(entry['file'].startswith('D:/projects/betaflight/'))

    def test_windows_tasks_use_bash_and_preserve_msystem(self):
        shell = setup.BuildShell.__new__(setup.BuildShell)
        shell.project = PureWindowsPath('D:/projects/betaflight')
        shell.compiler = PureWindowsPath('D:/arm/bin/arm-none-eabi-gcc.exe')
        shell.make = 'make'
        shell.bash = PureWindowsPath('C:/msys64/usr/bin/bash.exe')
        shell.env = {'PATH': 'test-path', 'MSYSTEM': 'UCRT64'}
        task = shell.task('build', ['CONFIG=BOARD', 'OPTIONS=ONE TWO', 'hex'], default=True)
        self.assertEqual(task['type'], 'process')
        self.assertEqual(task['args'][0], '-lc')
        self.assertIn("'OPTIONS=ONE TWO'", task['args'][1])
        self.assertIn('PATH=/d/arm/bin:', task['args'][1])
        self.assertIn('cd /d/projects/betaflight', task['args'][1])
        self.assertEqual(task['options']['env']['MSYSTEM'], 'UCRT64')

    def test_existing_configs_are_preserved_without_force(self):
        target = self.write('.vscode/settings.json', '{"custom": true}\n')
        with self.assertRaises(setup.SetupError):
            setup.write_outputs({target: {'new': True}}, force=False)
        self.assertEqual(target.read_text(), '{"custom": true}\n')
        self.assertEqual(list(target.parent.glob('*.bak')), [])

    def test_force_backs_up_before_writing(self):
        target = self.write('.vscode/settings.json', '{"custom": true}\n')
        with contextlib.redirect_stdout(io.StringIO()):
            setup.write_outputs({target: {'new': True}}, force=True)
        backup = list(target.parent.glob('*.bak'))
        self.assertEqual(len(backup), 1)
        self.assertEqual(backup[0].read_text(), '{"custom": true}\n')
        self.assertEqual(json.loads(target.read_text()), {'new': True})

    def test_clangd_yaml_is_written_as_text_and_backed_up(self):
        target = self.write('.clangd', 'CompileFlags:\n  Add: [-DOLD]\n')
        config = setup.clangd_project_config()
        with contextlib.redirect_stdout(io.StringIO()):
            setup.write_outputs({target: config}, force=True)
        self.assertEqual(target.read_text(), config)
        backup = list(self.project.glob('.clangd.*.bak'))
        self.assertEqual(len(backup), 1)
        self.assertIn('-DOLD', backup[0].read_text())

    def test_compiler_symlink_keeps_toolchain_prefix_name(self):
        real = self.write('toolchain/bin/arm-none-eabi-gcc-10.3.1', '#!/bin/sh\n')
        real.chmod(0o755)
        link = real.with_name('arm-none-eabi-gcc')
        try:
            link.symlink_to(real)
        except OSError:
            self.skipTest('cannot create symlinks')
        self.assertEqual(setup.executable(str(link)).name, 'arm-none-eabi-gcc')

    def test_gcc_mismatch_preserves_existing_files(self):
        self.write('Makefile', '# fixture\n')
        original = self.write('.vscode/tasks.json', '{"custom": true}')
        arguments = ['--project-path', str(self.project), '--force']
        with patch.object(setup, 'find_compiler', return_value=Path('/usr/bin/arm-none-eabi-gcc')), \
                patch.object(setup, 'run', return_value='99.0\n'), self.assertRaisesRegex(setup.SetupError, 'mismatch'):
            setup.main(arguments)
        self.assertEqual(original.read_text(), '{"custom": true}')
        self.assertFalse((self.project / 'compile_commands.json').exists())

    def test_symlink_output_is_rejected(self):
        if not hasattr(Path, 'symlink_to'):
            self.skipTest('symlinks unavailable')
        real = self.write('original.json', '{}')
        link = self.project / 'compile_commands.json'
        try:
            link.symlink_to(real)
        except OSError:
            self.skipTest('cannot create symlinks')
        with self.assertRaises(setup.SetupError):
            setup.write_outputs({link: []}, force=True)
        self.assertEqual(real.read_text(), '{}')

    def integration_project(self):
        if not shutil.which('make'):
            self.skipTest('GNU Make required')
        self.write('src/main/example.c', '#include "platform.h"\nint example;\n')
        self.write('User/configs/CUSTOM/config.h', '#define FC_TARGET_MCU STM32F405\n')
        compiler = self.write('toolchain/bin/arm-none-eabi-gcc', '#!/bin/sh\nprintf "10.3.1\\n"\n')
        compiler.chmod(0o755)
        clangd = self.write('clangd/bin/clangd', '#!/bin/sh\nprintf "clangd version 18.1.8\\n"\n')
        clangd.chmod(0o755)
        self.write('Makefile', 'TARGET ?= STM32F405\nCONFIG ?=\n'
                   'ifneq ($(CONFIG),)\nTARGET := STM32F405\nendif\n'
                   'TARGET_ELF = obj/main/betaflight_$(TARGET)$(if $(CONFIG),_$(CONFIG)).elf\n'
                   'TARGET_HEX = obj/betaflight_4.5.2_$(TARGET)$(if $(CONFIG),_$(CONFIG)).hex\n'
                   '.PHONY: hex clean\nhex: $(TARGET_ELF)\n'
                   '$(TARGET_ELF): src/main/example.c\n'
                   '\t$(ARM_SDK_PREFIX)gcc -c -o obj/example.o -I./src/main '
                   '-I$(CONFIG_DIR)/configs/$(CONFIG) -DUSE_CONFIG -DSTM32F405 '
                   '-mthumb -mcpu=cortex-m4 -std=gnu17 src/main/example.c\n'
                   'clean:\n\t@echo selected target only\n')
        return ['--project-path', str(self.project), '--compiler', str(compiler),
                '--board-name', 'CUSTOM', '--config-root', 'User', '--clangd-path', str(clangd)]

    @unittest.skipIf(__import__('os').name == 'nt', 'POSIX fixture compiler')
    def test_end_to_end_make_index_and_tasks(self):
        arguments = self.integration_project()
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(setup.main(arguments), 0)
        database = json.loads((self.project / 'compile_commands.json').read_text())
        self.assertEqual(len(database), 1)
        tasks = json.loads((self.project / '.vscode/tasks.json').read_text())['tasks']
        self.assertIn('CONFIG=CUSTOM', tasks[0]['args'])
        self.assertIn('CONFIG_DIR=' + str(self.project / 'User'), tasks[0]['args'])
        self.assertEqual(tasks[0]['group'], {'kind': 'build', 'isDefault': True})
        refresh = tasks[2]['args']
        self.assertEqual(refresh[refresh.index('--config-root') + 1], str(self.project / 'User'))
        self.assertEqual(refresh[refresh.index('--project-path') + 1], str(self.project))
        self.assertFalse((self.project / '.vscode/launch.json').exists())
        self.assertFalse((self.project / '.vscode/c_cpp_properties.json').exists())
        self.assertFalse((self.project / 'mk/local.mk').exists())
        self.assertIn('CompileFlags:', (self.project / '.clangd').read_text())
        settings = json.loads((self.project / '.vscode/settings.json').read_text())
        self.assertEqual(settings['clangd.path'], (self.project / 'clangd/bin/clangd').as_posix())
        self.assertEqual(settings['C_Cpp.intelliSenseEngine'], 'disabled')
        extensions = json.loads((self.project / '.vscode/extensions.json').read_text())
        self.assertEqual(extensions['recommendations'], ['llvm-vs-code-extensions.vscode-clangd'])

    @unittest.skipIf(__import__('os').name == 'nt', 'POSIX fixture compiler')
    def test_missing_clangd_preserves_existing_settings_and_index(self):
        arguments = self.integration_project()
        target = self.write('.vscode/settings.json', '{"custom": true}\n')
        database = self.write('compile_commands.json', '[]\n')
        with patch.object(setup, 'find_clangd', side_effect=setup.SetupError('missing clangd')), \
                self.assertRaisesRegex(setup.SetupError, 'missing clangd'):
            setup.main(arguments + ['--force'])
        self.assertEqual(target.read_text(), '{"custom": true}\n')
        self.assertEqual(database.read_text(), '[]\n')
        self.assertFalse((self.project / '.clangd').exists())

    @unittest.skipIf(__import__('os').name == 'nt', 'POSIX fixture compiler')
    def test_full_setup_preserves_legacy_cpp_properties(self):
        arguments = self.integration_project()
        legacy = self.write('.vscode/c_cpp_properties.json', '{"legacy": true}\n')
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(setup.main(arguments), 0)
        self.assertEqual(legacy.read_text(), '{"legacy": true}\n')

    @unittest.skipIf(__import__('os').name == 'nt', 'POSIX fixture compiler')
    def test_dry_run_never_queries_make_recipes_or_writes(self):
        arguments = self.integration_project()
        with patch.object(setup, 'make_artifacts', side_effect=AssertionError('must not query')), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(setup.main(arguments + ['--dry-run', '--init-submodules']), 0)
        self.assertFalse((self.project / 'compile_commands.json').exists())
        self.assertFalse((self.project / '.vscode').exists())
        self.assertFalse((self.project / '.clangd').exists())

    @unittest.skipIf(__import__('os').name == 'nt', 'POSIX fixture compiler')
    def test_refresh_only_preserves_vscode_and_overwrites_only_with_backup(self):
        arguments = self.integration_project()
        original = self.write('.vscode/tasks.json', '{"custom": true}\n')
        database = self.write('compile_commands.json', '[]\n')
        clangd = self.write('.clangd', 'CompileFlags:\n  Add: [-DUSER]\n')
        with patch.object(setup, 'find_clangd', side_effect=AssertionError('refresh needs no clangd')), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(setup.main(arguments + ['--refresh-only', '--force']), 0)
        self.assertEqual(original.read_text(), '{"custom": true}\n')
        self.assertIn('-DUSER', clangd.read_text())
        self.assertEqual(len(json.loads(database.read_text())), 1)
        self.assertEqual(len(list(self.project.glob('compile_commands.json.*.bak'))), 1)

    @unittest.skipIf(__import__('os').name == 'nt', 'POSIX fixture compiler')
    def test_elf_goal_uses_actual_make_artifact(self):
        arguments = self.integration_project()
        with contextlib.redirect_stdout(io.StringIO()):
            setup.main(arguments + ['--build-goal', 'elf'])
        task = json.loads((self.project / '.vscode/tasks.json').read_text())['tasks'][0]
        self.assertEqual(task['args'][-1], 'obj/main/betaflight_STM32F405_CUSTOM.elf')

    def test_openocd_missing_gdb_generates_flash_only(self):
        args = setup.parser().parse_args(['--openocd', 'openocd'])
        openocd = Path('/opt/openocd/bin/openocd')
        def find(value):
            if value == 'openocd':
                return openocd
            raise setup.SetupError('missing GDB')
        with patch.object(setup, 'executable', side_effect=find), contextlib.redirect_stdout(io.StringIO()):
            tasks, launch = setup.debug_files(args, self.project, Path('/opt/arm/bin/arm-none-eabi-gcc'),
                                             'STM32F405', {'ELF': 'obj/main/board.elf'})
        self.assertIsNone(launch)
        self.assertEqual(len(tasks), 1)
        self.assertIn('target/stm32f4x.cfg', tasks[0]['args'])
        self.assertEqual(tasks[0]['dependsOn'], 'Betaflight: build')
        self.assertNotIn('mass_erase', ' '.join(tasks[0]['args']))

    def test_openocd_uses_mcu_family_not_always_f4(self):
        args = setup.parser().parse_args(['--openocd', 'openocd', '--debug', 'GDB'])
        with patch.object(setup, 'executable', side_effect=lambda value: Path('/opt/' + Path(value).name)):
            tasks, launch = setup.debug_files(args, self.project, Path('/opt/arm/bin/arm-none-eabi-gcc'),
                                             'STM32H743', {'ELF': 'obj/main/board.elf'})
        self.assertIn('target/stm32h7x.cfg', tasks[0]['args'])
        configuration = launch['configurations'][0]
        self.assertEqual(configuration['type'], 'cortex-debug')
        self.assertEqual(configuration['preLaunchTask'], 'Betaflight: build')

    def test_openocd_unknown_target_requires_explicit_config(self):
        args = setup.parser().parse_args(['--openocd', 'openocd'])
        with patch.object(setup, 'executable', return_value=Path('/opt/openocd')), \
                self.assertRaisesRegex(setup.SetupError, 'Cannot infer'):
            setup.debug_files(args, self.project, Path('/opt/arm/bin/arm-none-eabi-gcc'), 'AT32F435', None)


if __name__ == '__main__':
    unittest.main()
