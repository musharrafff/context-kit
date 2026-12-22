# Context Kit installer for Windows. Safe to run again to upgrade.
#   irm https://raw.githubusercontent.com/musharrafff/context-kit/main/install.ps1 | iex
# It downloads the public code, keeps any existing private folder, and opens guided setup.
$ErrorActionPreference = "Stop"
function Install-ContextKit {
    $repo = if ($env:CONTEXT_KIT_REPO) { $env:CONTEXT_KIT_REPO } else { "musharrafff/context-kit" }
    $target = if ($env:CONTEXT_KIT_HOME) { $env:CONTEXT_KIT_HOME } else { Join-Path $HOME "Context Kit" }
    $url = if ($env:CONTEXT_KIT_URL) { $env:CONTEXT_KIT_URL } else { "https://github.com/$repo/archive/refs/heads/main.zip" }
    if ($url -like "*OWNER/*") {
        Write-Host "This copy has no GitHub address yet. Set `$env:CONTEXT_KIT_REPO = 'account/context-kit' and run it again."
        return
    }
    if ((Test-Path $target) -and (Get-ChildItem $target -Force | Select-Object -First 1) -and -not (Test-Path (Join-Path $target "kit.py"))) {
        Write-Host "$target exists and is not Context Kit. Set `$env:CONTEXT_KIT_HOME to another folder."
        return
    }
    $work = Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid())
    New-Item -ItemType Directory $work | Out-Null
    try {
        Write-Host "Downloading Context Kit"
        Invoke-WebRequest -UseBasicParsing $url -OutFile (Join-Path $work "kit.zip")
        Expand-Archive (Join-Path $work "kit.zip") (Join-Path $work "out")
        $source = @(Get-ChildItem (Join-Path $work "out") -Directory)
        if ($source.Count -ne 1 -or -not (Test-Path (Join-Path $source[0].FullName "kit.py"))) {
            throw "The download is not a Context Kit package."
        }
        New-Item -ItemType Directory -Force $target | Out-Null
        # Company data and generated copies are never touched.
        Get-ChildItem $source[0].FullName -Force | Where-Object { $_.Name -notin "private", "preview", "dist" } |
            Copy-Item -Destination $target -Recurse -Force
    } finally {
        Remove-Item $work -Recurse -Force
    }
    Write-Host "Installed in $target"
    if ($env:CONTEXT_KIT_SETUP -ne "no") { & (Join-Path $target "Start.bat") }
}
Install-ContextKit
