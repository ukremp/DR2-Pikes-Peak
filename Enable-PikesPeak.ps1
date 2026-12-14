# Turns Pikes Peak on: copies the plugin into the game folder as xinput9_1_0.dll.
# Game files are not modified. Also reports whether New England is stock.
$ErrorActionPreference = 'Stop'
$here   = $PSScriptRoot
$game   = Split-Path $here -Parent
$hashes = Get-Content (Join-Path $here 'hashes.json') -Raw | ConvertFrom-Json
function Sha($p) { (Get-FileHash -LiteralPath $p -Algorithm SHA256).Hash }

if (Get-Process -Name 'dirtrally2' -ErrorAction SilentlyContinue) { throw 'Close DiRT Rally 2.0 first.' }
$src = Join-Path $here 'plugin\xinput9_1_0.dll'
$dst = Join-Path $game 'xinput9_1_0.dll'
if ((Sha $src) -ne $hashes.plugin) { throw "plugin\xinput9_1_0.dll failed its hash check. Nothing changed." }
foreach ($f in @(@('pikes\usa__pikes_peak.nefs', $hashes.pikes), @('pikes_frontend.nefs', $hashes.frontend),
                 @('pikes\usa__pikes_peak_gravel.nefs', $hashes.gravel))) {
    $p = Join-Path $here $f[0]
    if (-not (Test-Path -LiteralPath $p)) { throw "$($f[0]) is missing. Nothing changed." }
    if ((Sha $p) -ne $f[1]) { throw "$($f[0]) failed its hash check. Nothing changed." }
}
if (Test-Path -LiteralPath $dst) {
    $cur = Sha $dst
    if ($cur -eq $hashes.plugin) { Write-Output 'Pikes Peak plugin is already enabled.' }
    elseif (Test-Path -LiteralPath (Join-Path $here 'plugin\xinput9_1_0.dll')) {
        # an older build of this plugin, or something else: refuse unless it is one of ours (it logs to this folder)
        $ours = Select-String -LiteralPath $dst -Pattern 'Pikes Peak plugin' -SimpleMatch -Quiet
        if (-not $ours) { throw "A different xinput9_1_0.dll is in the game folder ($cur). Nothing changed." }
        Copy-Item -LiteralPath $src -Destination $dst -Force
        Write-Output 'Pikes Peak plugin updated to the current build.'
    }
} else {
    Copy-Item -LiteralPath $src -Destination $dst
    Write-Output 'Pikes Peak plugin enabled.'
}
if ((Sha $dst) -ne $hashes.plugin) { throw 'Installed plugin failed its hash check.' }

$ne = Join-Path $game 'locations\usa__usa_rally_01.nefs'
if ((Sha $ne) -eq $hashes.stock) { Write-Output 'New England archive: stock.' }
else { Write-Output 'WARNING: locations\usa__usa_rally_01.nefs is not stock. Use Steam "verify integrity of game files".' }
$patch = Join-Path $here 'Patch-ResetLines.ps1'   # the owner's old reset-lines tool; not in the repository
if (Test-Path -LiteralPath $patch) { & $patch -Action Status }
