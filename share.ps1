# Shares the app over ngrok for phone / remote testing.
#
#   powershell -ExecutionPolicy Bypass -File share.ps1
#
# Close any old "ssh -N -L 8200..." and "ngrok" windows first.
#
# Why this instead of "npm run dev" + "ngrok http 5173":
#  - It serves the BUILT app (one bundled file) rather than the dev server
#    (70+ separate files that reload whenever code is edited), which is what
#    made the page go white or fail to load on phones and normal browsers.
#  - The SSH tunnel to the backend sends keep-alives and reconnects by itself
#    when the network drops it, instead of dying silently.
#
# After changing frontend code, run "npm run build" in the afyaco folder and
# refresh the page - no need to restart this script. "npm run dev" on
# localhost:5173 still works alongside it for development.

$ErrorActionPreference = 'Stop'
$frontend = Join-Path $PSScriptRoot 'afyaco'
$port = 4173

$tunnel = 'while ($true) { Write-Host "[tunnel] connecting to the backend..."; ' +
          'ssh -N -o ServerAliveInterval=15 -o ServerAliveCountMax=3 -o TCPKeepAlive=yes -o ExitOnForwardFailure=yes ' +
          '-L 8200:localhost:9028 afyaco-devserver; ' +
          'Write-Host "[tunnel] dropped - reconnecting in 3s"; Start-Sleep -Seconds 3 }'
Start-Process powershell -ArgumentList '-NoExit', '-Command', $tunnel

Push-Location $frontend
try {
    Write-Host '[build] building the app...'
    npm run build
    if ($LASTEXITCODE -ne 0) { throw 'Build failed - fix the error above and run this script again.' }
    Start-Process powershell -WorkingDirectory $frontend -ArgumentList '-NoExit', '-Command', "npx vite preview --port $port --strictPort"
} finally {
    Pop-Location
}

Start-Sleep -Seconds 3
ngrok http $port
