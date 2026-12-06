param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('codex', 'claude', 'opencode', 'antigravity', 'qwen', 'github_copilot', 'cursor_agent')]
    [string]$Provider
)

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$OutputEncoding = [Console]::OutputEncoding

function Write-Step([string]$Message) {
    Write-Output "[Chaco] $Message"
}

function Refresh-ProcessPath {
    $machine = [Environment]::GetEnvironmentVariable('Path', 'Machine')
    $user = [Environment]::GetEnvironmentVariable('Path', 'User')
    $env:Path = @($machine, $user) -join ';'
}

function Require-Npm([int]$MinimumNodeMajor) {
    $node = Get-Command node.exe, node -ErrorAction SilentlyContinue | Select-Object -First 1
    $npm = Get-Command npm.cmd, npm -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $node -or -not $npm) {
        throw "需要 Node.js $MinimumNodeMajor+ 与 npm。请先从 https://nodejs.org/ 安装 Node.js LTS。"
    }
    $versionText = (& $node.Source --version 2>$null | Select-Object -First 1)
    $major = 0
    if ($versionText -match 'v?(\d+)') { $major = [int]$Matches[1] }
    if ($major -lt $MinimumNodeMajor) {
        throw "当前 Node.js 为 $versionText，需要 Node.js $MinimumNodeMajor+。"
    }
    return $npm.Source
}

function Install-NpmPackage([string]$PackageName, [int]$MinimumNodeMajor) {
    $npm = Require-Npm $MinimumNodeMajor
    Write-Step "通过 npm 安装 $PackageName"
    & $npm install --global $PackageName
    if ($LASTEXITCODE -ne 0) { throw "npm 安装失败，退出码 $LASTEXITCODE" }
}

function Invoke-OfficialInstaller([string]$Uri, [string]$Name) {
    $temporary = Join-Path $env:TEMP "chaco-$Name-installer-$PID.ps1"
    try {
        Write-Step "从官方地址下载安装脚本：$Uri"
        Invoke-WebRequest -UseBasicParsing -Uri $Uri -OutFile $temporary
        & powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File $temporary
        if ($LASTEXITCODE -ne 0) { throw "$Name 官方安装脚本失败，退出码 $LASTEXITCODE" }
    }
    finally {
        Remove-Item -LiteralPath $temporary -Force -ErrorAction SilentlyContinue
    }
}

function Configure-ClaudeGitBash {
    $candidates = @()
    foreach ($root in @($env:ProgramFiles, ${env:ProgramFiles(x86)}, $env:LOCALAPPDATA)) {
        if (-not $root) { continue }
        $relative = if ($root -eq $env:LOCALAPPDATA) { 'Programs\Git\bin\bash.exe' } else { 'Git\bin\bash.exe' }
        $candidate = Join-Path $root $relative
        if (Test-Path -LiteralPath $candidate) { $candidates += $candidate }
    }
    $gitBash = $candidates | Select-Object -First 1
    if ($gitBash) {
        [Environment]::SetEnvironmentVariable('CLAUDE_CODE_GIT_BASH_PATH', $gitBash, 'User')
        $env:CLAUDE_CODE_GIT_BASH_PATH = $gitBash
        Write-Step "已设置 CLAUDE_CODE_GIT_BASH_PATH=$gitBash"
    }
    else {
        Write-Step '未发现 Git Bash；Claude Code 原生 Windows 模式可能需要先安装 Git for Windows。'
    }
}

switch ($Provider) {
    'codex' {
        Install-NpmPackage '@openai/codex@latest' 18
        $binaryNames = @('codex.cmd', 'codex.exe', 'codex')
    }
    'claude' {
        Install-NpmPackage '@anthropic-ai/claude-code' 18
        Configure-ClaudeGitBash
        $binaryNames = @('claude.cmd', 'claude.exe', 'claude')
    }
    'opencode' {
        Install-NpmPackage '@opencode/cli' 20
        $binaryNames = @('opencode.cmd', 'opencode.exe', 'opencode')
    }
    'antigravity' {
        Invoke-OfficialInstaller 'https://antigravity.google/cli/install.ps1' 'antigravity'
        $binaryNames = @('agy.exe', 'agy.cmd', 'agy')
    }
    'qwen' {
        Install-NpmPackage '@qwen-code/qwen-code@latest' 22
        $binaryNames = @('qwen.cmd', 'qwen.exe', 'qwen')
    }
    'github_copilot' {
        $winget = Get-Command winget.exe, winget -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($winget) {
            Write-Step '通过 WinGet 安装 GitHub Copilot CLI'
            & $winget.Source install --id GitHub.Copilot --exact --silent --accept-package-agreements --accept-source-agreements
            if ($LASTEXITCODE -ne 0) { throw "WinGet 安装失败，退出码 $LASTEXITCODE" }
        }
        else {
            Install-NpmPackage '@github/copilot' 22
        }
        $binaryNames = @('copilot.exe', 'copilot.cmd', 'copilot')
    }
    'cursor_agent' {
        Invoke-OfficialInstaller 'https://cursor.com/install?win32=true' 'cursor-agent'
        $binaryNames = @('agent.exe', 'cursor-agent.exe', 'agent.cmd', 'cursor-agent.cmd', 'agent', 'cursor-agent')
    }
}

Refresh-ProcessPath
$binary = $binaryNames |
    ForEach-Object { Get-Command $_ -ErrorAction SilentlyContinue | Select-Object -First 1 } |
    Where-Object { $_ } |
    Select-Object -First 1

if (-not $binary) {
    throw '安装命令已完成，但当前用户 PATH 中仍找不到 CLI 可执行文件。请重新登录 Windows 后再刷新。'
}

Write-Step "验证成功：$($binary.Source)"
Write-Output "CHACO_BINARY_PATH=$($binary.Source)"

