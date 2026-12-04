# Turns Pikes Peak off: removes the plugin (xinput9_1_0.dll) from the game folder. Nothing else needs undoing:
# the game's own files are never modified. The plugin stays in .\plugin for Enable-PikesPeak.ps1.
$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$dst  = Join-Path (Split-Path $here -Parent) 'xinput9_1_0.dll'
if (Get-Process -Name 'dirtrally2' -ErrorAction SilentlyContinue) { throw 'Close DiRT Rally 2.0 first.' }
if (-not (Test-Path -LiteralPath $dst)) { Write-Output 'Pikes Peak plugin is not enabled.'; return }
if (-not (Select-String -LiteralPath $dst -Pattern 'Pikes Peak plugin' -SimpleMatch -Quiet)) {
    throw 'The xinput9_1_0.dll in the game folder is not the Pikes Peak plugin. Nothing changed.'
}
Remove-Item -LiteralPath $dst
Write-Output 'Pikes Peak plugin disabled. The game is fully stock again.'
