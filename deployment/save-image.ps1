# Build both demo images and write them to deployment/marginalia-images.tar.
# Image names, the agent URL, and the nginx port are read from deployment/.env.
#
# On the demo host:
#   docker load -i marginalia-images.tar
#   docker compose up -d
# Copy nginx/marginalia.delegant.online.conf into the host nginx and reload. HTTP only.

$ErrorActionPreference = "Stop"

$deploy = $PSScriptRoot
$repo = Resolve-Path (Join-Path $deploy "..")
$envFile = Join-Path $deploy ".env"

if (-not (Test-Path $envFile)) {
  throw "Missing deployment/.env. Copy deployment/.env.example to deployment/.env and fill it in."
}

$vars = @{}
foreach ($line in Get-Content $envFile) {
  $trimmed = $line.Trim()
  if (-not $trimmed -or $trimmed.StartsWith("#")) {
    continue
  }
  $eq = $trimmed.IndexOf("=")
  if ($eq -lt 1) {
    continue
  }
  $key = $trimmed.Substring(0, $eq).Trim()
  $value = $trimmed.Substring($eq + 1).Trim()
  if (
    ($value.StartsWith('"') -and $value.EndsWith('"')) -or
    ($value.StartsWith("'") -and $value.EndsWith("'"))
  ) {
    $value = $value.Substring(1, $value.Length - 2)
  }
  $vars[$key] = $value
}

foreach ($name in @("WEB_IMAGE", "AGENT_IMAGE", "AGENT_API_URL", "WEB_PORT")) {
  if (-not $vars[$name]) {
    throw "deployment/.env is missing $name"
  }
}

$webImage = $vars["WEB_IMAGE"]
$agentImage = $vars["AGENT_IMAGE"]
$agentUrl = $vars["AGENT_API_URL"]
$webPort = $vars["WEB_PORT"]

Write-Host "Building $agentImage"
docker build -f (Join-Path $deploy "Dockerfile.agent") -t $agentImage $repo
if ($LASTEXITCODE -ne 0) {
  throw "Agent image build failed"
}

Write-Host "Building $webImage"
docker build `
  -f (Join-Path $deploy "Dockerfile.web") `
  --build-arg "AGENT_API_URL=$agentUrl" `
  -t $webImage `
  (Join-Path $repo "apps\web")
if ($LASTEXITCODE -ne 0) {
  throw "Web image build failed"
}

$tar = Join-Path $deploy "marginalia-images.tar"
Write-Host "Writing $tar"
docker save -o $tar $agentImage $webImage
if ($LASTEXITCODE -ne 0) {
  throw "docker save failed"
}

$nginx = Join-Path $deploy "nginx\marginalia.delegant.online.conf"
$conf = Get-Content $nginx -Raw
if ($conf -notmatch "proxy_pass http://127\.0\.0\.1:\d+;") {
  throw "nginx config has no proxy_pass line to update"
}
$updated = [regex]::Replace(
  $conf,
  "proxy_pass http://127\.0\.0\.1:\d+;",
  "proxy_pass http://127.0.0.1:${webPort};"
)
$utf8 = New-Object System.Text.UTF8Encoding $false
[System.IO.File]::WriteAllText($nginx, $updated, $utf8)

Write-Host "Saved $tar"
Write-Host "nginx proxies marginalia.delegant.online to 127.0.0.1:${webPort}"
