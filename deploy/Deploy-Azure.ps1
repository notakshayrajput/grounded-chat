param(
    [string]$Subscription = 'Azure subscription 1',
    [string]$ResourceGroup = 'rg-ask-akshay',
    [string]$AppName = 'ask-akshay-api-39274'
)
$ErrorActionPreference = 'Stop'
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $ProjectRoot '.venv\Scripts\python.exe'
Push-Location $ProjectRoot
try {
    & $Python -m unittest -q test_chat test_api test_search test_vector_store
    if ($LASTEXITCODE -ne 0) { throw 'Offline tests failed.' }
    & $Python deploy/prepare.py
    if ($LASTEXITCODE -ne 0) { throw 'Deployment preparation failed.' }
    & az functionapp config appsettings set --subscription $Subscription --resource-group $ResourceGroup --name $AppName --settings '@storage/azure/appsettings.json' --output none --only-show-errors
    if ($LASTEXITCODE -ne 0) { throw 'App settings update failed.' }
    & az functionapp deployment source config-zip --subscription $Subscription --resource-group $ResourceGroup --name $AppName --src storage/azure/app.zip --build-remote true --output none --only-show-errors
    if ($LASTEXITCODE -ne 0) { throw 'Deployment failed. Inspect the Azure deployment status before retrying.' }
    $Hostname = & az functionapp show --subscription $Subscription --resource-group $ResourceGroup --name $AppName --query 'properties.defaultHostName || defaultHostName' --output tsv --only-show-errors
    if ($LASTEXITCODE -ne 0 -or -not $Hostname) { throw 'Unable to read the deployed hostname.' }
    $Health = Invoke-RestMethod -Uri "https://$Hostname/health" -TimeoutSec 60
    if ($Health.status -ne 'ok') { throw 'The deployed health check did not succeed.' }
    Write-Output "API health verified: https://$Hostname/health"
} finally {
    Pop-Location
}
