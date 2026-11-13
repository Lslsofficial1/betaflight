<#
.SYNOPSIS
Configure Betaflight ARM GCC builds and VS Code clangd (PowerShell 5.1+).
.DESCRIPTION
Thin wrapper around setup_betaflight.py; see SETUP.md for prerequisites and
parameter meanings. Existing files require -Force and are backed up first.
.EXAMPLE
.\fast_set_up\setup-betaflight.ps1 -BoardName HAJIMI_F405_PRO -ConfigRoot User -DryRun
#>
[CmdletBinding()]
param(
    [string]$ProjectPath = (Split-Path -Parent $PSScriptRoot),
    [string]$ToolchainPath,
    [string]$Compiler,
    [string]$ClangdPath,
    [string]$TargetMCU,
    [string]$BoardName,
    [string]$ConfigRoot,
    [Alias('GitBashPath')][string]$BashPath,
    [string]$MakeCommand = 'make',
    [ValidateRange(1, 1024)][int]$Jobs = 4,
    [ValidateSet('hex', 'binary', 'elf', 'fwo')][string]$BuildGoal = 'hex',
    [ValidateSet('release', 'INFO', 'GDB')][string]$Debug = 'release',
    [string[]]$MakeArg = @(),
    [string]$OpenOCD,
    [string]$OpenOCDPath,
    [string]$OpenOCDScripts,
    [string]$OpenOCDInterface = 'interface/cmsis-dap.cfg',
    [string]$OpenOCDTargetCfg,
    [ValidateRange(1, 100000)][int]$AdapterSpeed = 1000,
    [string]$Gdb,
    [string]$PythonCommand,
    [switch]$InitSubmodules,
    [switch]$RefreshOnly,
    [switch]$DryRun,
    [switch]$Force,
    [switch]$Help
)

$ErrorActionPreference = 'Stop'
$pythonArgs = @((Join-Path $PSScriptRoot 'setup_betaflight.py'))
if ($Help) {
    $pythonArgs += '--help'
} else {
    $parameters = @{
        'project-path' = $ProjectPath; 'toolchain-path' = $ToolchainPath
        'compiler' = $Compiler; 'clangd-path' = $ClangdPath
        'target-mcu' = $TargetMCU; 'board-name' = $BoardName
        'config-root' = $ConfigRoot; 'bash-path' = $BashPath
        'make-command' = $MakeCommand; 'jobs' = $Jobs; 'build-goal' = $BuildGoal
        'debug' = $Debug; 'openocd' = $OpenOCD; 'openocd-scripts' = $OpenOCDScripts
        'openocd-interface' = $OpenOCDInterface; 'openocd-target-cfg' = $OpenOCDTargetCfg
        'adapter-speed' = $AdapterSpeed; 'gdb' = $Gdb
    }
    if ($OpenOCDPath) {
        if ($OpenOCD) { throw 'Use -OpenOCD or -OpenOCDPath, not both.' }
        $executable = if ($env:OS -eq 'Windows_NT') { 'openocd.exe' } else { 'openocd' }
        $parameters['openocd'] = Join-Path $OpenOCDPath "bin/$executable"
        if (-not $OpenOCDScripts) {
            $parameters['openocd-scripts'] = Join-Path $OpenOCDPath 'share/openocd/scripts'
        }
    }
    foreach ($key in $parameters.Keys) {
        if ("$($parameters[$key])" -ne '') {
            $pythonArgs += @("--$key", "$($parameters[$key])")
        }
    }
    foreach ($argument in $MakeArg) { $pythonArgs += "--make-arg=$argument" }
    if ($InitSubmodules) { $pythonArgs += '--init-submodules' }
    if ($RefreshOnly) { $pythonArgs += '--refresh-only' }
    if ($DryRun) { $pythonArgs += '--dry-run' }
    if ($Force) { $pythonArgs += '--force' }
}

if ($PythonCommand) {
    & $PythonCommand @pythonArgs
} elseif (Get-Command py -ErrorAction SilentlyContinue) {
    & py -3 @pythonArgs
} elseif (Get-Command python3 -ErrorAction SilentlyContinue) {
    & python3 @pythonArgs
} elseif (Get-Command python -ErrorAction SilentlyContinue) {
    & python @pythonArgs
} else {
    throw 'Python 3.8+ was not found. Install Python or pass -PythonCommand.'
}
if ($LASTEXITCODE -ne 0) { throw "Betaflight setup failed (exit code $LASTEXITCODE)." }
