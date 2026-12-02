<#
.SYNOPSIS
    Export Teams call queues, their agents and the tenant's phone numbers for
    the M365 Insights Portal.

.DESCRIPTION
    Teams call queues are not exposed in Microsoft Graph, so this script reads
    them with Teams PowerShell and writes a JSON file. The portal reads that
    file and checks every agent against the directory to find empty queues and
    departed users who are still assigned (ADR-0008).

    The portal never runs PowerShell itself. It only reads this file.

    THREE WAYS TO SIGN IN

      -Auth Interactive  (default)
          Signs in as you. Use this to run the export by hand - for example
          once a week. Needs the Teams administrator rights you already use.

      -Auth Secret
          Signs in as the portal's collection app with its client secret, so
          it can run as a scheduled task. Needs the app to hold
          Organization.Read.All AND a Microsoft Entra directory role. Teams
          PowerShell takes its permissions from the directory role in the
          token, not from API permissions - without the role it connects and
          returns nothing.

      -Auth Certificate
          As Secret, but with COLLECTION_CERT_THUMBPRINT. The certificate must
          be in the CURRENT USER certificate store of the account running it.

    If app sign-in fails with "Could not load file or assembly
    Microsoft.IdentityModel.JsonWebTokens", run the script in PowerShell 7
    (pwsh.exe) rather than Windows PowerShell 5.1.

.PARAMETER Auth
    Interactive (default), Secret or Certificate.

.PARAMETER OutputPath
    Where to write the JSON. Defaults to CALL_QUEUE_EXPORT_PATH from .env, or
    data\call_queues.json in the app folder. The portal must read the SAME
    path, so on the deployment server point this at the live app's data
    folder, or set CALL_QUEUE_EXPORT_PATH to an absolute path in both copies
    of .env.

.PARAMETER EnvPath
    The .env file to read. Defaults to the app folder.

.EXAMPLE
    .\scripts\export_call_queues.ps1
    Sign in interactively and export.

.EXAMPLE
    pwsh -File .\scripts\export_call_queues.ps1 -Auth Secret
    Export unattended as the collection app, e.g. from a scheduled task.
#>
[CmdletBinding()]
param(
    [ValidateSet('Interactive', 'Secret', 'Certificate')]
    [string]$Auth = 'Interactive',
    [string]$OutputPath,
    [string]$EnvPath
)

$ErrorActionPreference = 'Stop'

$appRoot = Split-Path -Parent $PSScriptRoot
if (-not $EnvPath) { $EnvPath = Join-Path $appRoot '.env' }

# --- Configuration ------------------------------------------------------

function Read-DotEnv {
    param([string]$Path)
    $values = @{}
    if (-not (Test-Path -LiteralPath $Path)) { return $values }
    foreach ($line in Get-Content -LiteralPath $Path) {
        $trimmed = $line.Trim()
        if (-not $trimmed -or $trimmed.StartsWith('#')) { continue }
        $split = $trimmed.IndexOf('=')
        if ($split -lt 1) { continue }
        $values[$trimmed.Substring(0, $split).Trim()] = $trimmed.Substring($split + 1).Trim()
    }
    return $values
}

$config = Read-DotEnv -Path $EnvPath

if (-not $OutputPath) {
    $configured = $config['CALL_QUEUE_EXPORT_PATH']
    if (-not $configured) { $configured = 'data\call_queues.json' }
    if ([System.IO.Path]::IsPathRooted($configured)) {
        $OutputPath = $configured
    } else {
        $OutputPath = Join-Path $appRoot $configured
    }
}

# --- Module -------------------------------------------------------------

$available = Get-Module -ListAvailable -Name MicrosoftTeams | Sort-Object Version -Descending
if (-not $available) {
    throw 'The MicrosoftTeams PowerShell module is not installed. Install with: Install-Module MicrosoftTeams -Scope CurrentUser'
}
$newest = $available[0]
if ($Auth -ne 'Interactive' -and $newest.Version -lt [version]'4.7.1') {
    throw ("MicrosoftTeams $($newest.Version) is installed, but app sign-in needs 4.7.1 or later. " +
           'Update with: Update-Module MicrosoftTeams -Force')
}
Import-Module MicrosoftTeams -RequiredVersion $newest.Version -ErrorAction Stop
Write-Host "MicrosoftTeams module $($newest.Version), PowerShell $($PSVersionTable.PSVersion)"

# --- Sign in ------------------------------------------------------------

$tenantId = $config['TENANT_ID']
$applicationId = $config['COLLECTION_CLIENT_ID']

switch ($Auth) {
    'Interactive' {
        Write-Host 'Signing in interactively ...'
        if ($tenantId) {
            Connect-MicrosoftTeams -TenantId $tenantId | Out-Null
        } else {
            Connect-MicrosoftTeams | Out-Null
        }
    }
    'Certificate' {
        $thumbprint = $config['COLLECTION_CERT_THUMBPRINT']
        if (-not $tenantId -or -not $applicationId -or -not $thumbprint) {
            throw "TENANT_ID, COLLECTION_CLIENT_ID and COLLECTION_CERT_THUMBPRINT must be set in $EnvPath"
        }
        Write-Host "Signing in as application $applicationId (certificate) ..."
        Connect-MicrosoftTeams -CertificateThumbprint $thumbprint -ApplicationId $applicationId -TenantId $tenantId | Out-Null
    }
    'Secret' {
        $clientSecret = $config['COLLECTION_CLIENT_SECRET']
        if (-not $tenantId -or -not $applicationId -or -not $clientSecret) {
            throw "TENANT_ID, COLLECTION_CLIENT_ID and COLLECTION_CLIENT_SECRET must be set in $EnvPath"
        }
        Write-Host "Signing in as application $applicationId (client secret) ..."
        # A client secret is accepted only through two tokens: one for Graph,
        # one for the Skype and Teams Tenant Admin API. Do NOT add that second
        # resource as an API permission on the app - Microsoft documents that
        # doing so can cause failures. The token is requested directly instead.
        $tokenUri = "https://login.microsoftonline.com/$tenantId/oauth2/v2.0/token"
        $graphToken = (Invoke-RestMethod -Method POST -Uri $tokenUri -Body @{
            grant_type = 'client_credentials'; client_id = $applicationId
            client_secret = $clientSecret; scope = 'https://graph.microsoft.com/.default'
        }).access_token
        $teamsToken = (Invoke-RestMethod -Method POST -Uri $tokenUri -Body @{
            grant_type = 'client_credentials'; client_id = $applicationId
            client_secret = $clientSecret; scope = '48ac35b8-9aa8-4d74-927d-1f4a14a0b239/.default'
        }).access_token
        Connect-MicrosoftTeams -AccessTokens @("$graphToken", "$teamsToken") | Out-Null
    }
}

# --- Helpers ------------------------------------------------------------

function Get-Value {
    # Property names drift between module versions. Reading through a helper
    # means a renamed property yields null instead of ending the export.
    param($Object, [string[]]$Names)
    foreach ($name in $Names) {
        if ($null -ne $Object -and $Object.PSObject.Properties.Name -contains $name) {
            $value = $Object.$name
            if ($null -ne $value -and "$value" -ne '') { return $value }
        }
    }
    return $null
}

function ConvertTo-Text {
    param($Value)
    if ($null -eq $Value) { return $null }
    if ($Value -is [string]) { return $Value }
    $id = Get-Value -Object $Value -Names @('ObjectId', 'Id', 'Identity')
    if ($id) { return "$id" }
    return "$Value"
}

# --- Read every queue ---------------------------------------------------
# Get-CsCallQueue returns only the first 100 queues unless asked for more, so
# page until a short page comes back. A tenant with more than 100 queues would
# otherwise lose the rest without any warning.

Write-Host 'Reading call queues ...'
$queues = @()
$pageSize = 100
$skip = 0
do {
    # Sorted by name so successive pages are stable and none are skipped or
    # repeated.
    #
    # Do NOT add -ExcludeContent: it returns only each queue's name and id -
    # no agents, users, groups or resource accounts - and every queue then
    # looks empty. (v26 made exactly that mistake.)
    $page = @(Get-CsCallQueue -First $pageSize -Skip $skip -Sort 'Name' -WarningAction SilentlyContinue -ErrorAction Stop)
    $queues += $page
    $skip += $pageSize
} while ($page.Count -eq $pageSize -and $skip -lt 10000)
Write-Host "Found $($queues.Count) call queue(s)."

if ($queues.Count -eq 0 -and $Auth -ne 'Interactive') {
    Write-Warning ('No call queues were returned. When signed in as the app this almost always means the ' +
                   'service principal has no Microsoft Entra directory role. The export will still be written.')
}

# Resource accounts are shared between queues; look each up once.
$resourceAccounts = @{}
function Resolve-ResourceAccount {
    param([string]$ObjectId)
    if (-not $ObjectId) { return $null }
    if ($resourceAccounts.ContainsKey($ObjectId)) { return $resourceAccounts[$ObjectId] }
    $account = [ordered]@{ objectId = $ObjectId; displayName = $null; userPrincipalName = $null; phoneNumber = $null }
    try {
        $instance = Get-CsOnlineApplicationInstance -Identity $ObjectId -ErrorAction Stop
        $account.displayName = Get-Value -Object $instance -Names @('DisplayName')
        $account.userPrincipalName = Get-Value -Object $instance -Names @('UserPrincipalName')
        $account.phoneNumber = Get-Value -Object $instance -Names @('PhoneNumber')
    } catch {
        Write-Warning "Could not read resource account $ObjectId : $($_.Exception.Message)"
    }
    $resourceAccounts[$ObjectId] = $account
    return $account
}

$exported = foreach ($queue in $queues) {
    $name = Get-Value -Object $queue -Names @('Name')
    Write-Host "  $name"

    $channelId = ConvertTo-Text (Get-Value -Object $queue -Names @('ChannelId'))

    # Users assigned directly to the queue. They stay assigned until someone
    # removes them by hand - the root cause of queues filling with leavers.
    $direct = New-Object 'System.Collections.Generic.HashSet[string]'
    foreach ($user in @(Get-Value -Object $queue -Names @('Users'))) {
        $id = ConvertTo-Text $user
        if ($id) { [void]$direct.Add($id) }
    }

    $agents = New-Object 'System.Collections.Generic.List[object]'
    $seen = New-Object 'System.Collections.Generic.HashSet[string]'

    # The Agents list is the queue's effective roster, including people who
    # come from a group or team channel. Anyone in it who was not assigned
    # directly arrived through the group or channel.
    foreach ($agent in @(Get-Value -Object $queue -Names @('Agents'))) {
        $id = ConvertTo-Text (Get-Value -Object $agent -Names @('ObjectId', 'Id'))
        if (-not $id -or -not $seen.Add($id)) { continue }
        if ($direct.Contains($id)) { $via = 'Direct' } elseif ($channelId) { $via = 'Channel' } else { $via = 'Group' }
        $agents.Add([ordered]@{
            objectId    = $id
            kind        = 'User'
            assignedVia = $via
            optIn       = Get-Value -Object $agent -Names @('OptIn')
        })
    }
    # Directly assigned users missing from the roster are still listed.
    foreach ($id in $direct) {
        if ($seen.Add($id)) {
            $agents.Add([ordered]@{ objectId = $id; kind = 'User'; assignedVia = 'Direct'; optIn = $null })
        }
    }
    foreach ($list in @(Get-Value -Object $queue -Names @('DistributionLists'))) {
        $id = ConvertTo-Text $list
        if ($id -and $seen.Add($id)) {
            $agents.Add([ordered]@{ objectId = $id; kind = 'Group'; assignedVia = 'Group'; optIn = $null })
        }
    }
    if ($channelId -and $seen.Add($channelId)) {
        $agents.Add([ordered]@{ objectId = $channelId; kind = 'Channel'; assignedVia = 'Channel'; optIn = $null })
    }

    $accounts = @()
    foreach ($instanceId in @(Get-Value -Object $queue -Names @('ApplicationInstances'))) {
        $resolved = Resolve-ResourceAccount -ObjectId (ConvertTo-Text $instanceId)
        if ($resolved) { $accounts += $resolved }
    }

    [ordered]@{
        queueId           = ConvertTo-Text (Get-Value -Object $queue -Names @('Identity', 'Id'))
        name              = $name
        queueType         = $(if ($channelId) { 'Channel' } else { 'Users and Groups' })
        routingMethod     = ConvertTo-Text (Get-Value -Object $queue -Names @('RoutingMethod'))
        agentAlertTime    = Get-Value -Object $queue -Names @('AgentAlertTime')
        overflowThreshold = Get-Value -Object $queue -Names @('OverflowThreshold')
        overflowAction    = ConvertTo-Text (Get-Value -Object $queue -Names @('OverflowAction'))
        overflowTarget    = ConvertTo-Text (Get-Value -Object $queue -Names @('OverflowActionTarget'))
        timeoutThreshold  = Get-Value -Object $queue -Names @('TimeoutThreshold')
        timeoutAction     = ConvertTo-Text (Get-Value -Object $queue -Names @('TimeoutAction'))
        timeoutTarget     = ConvertTo-Text (Get-Value -Object $queue -Names @('TimeoutActionTarget'))
        resourceAccounts  = $accounts
        agents            = $agents
    }
}

# --- Sanity check -------------------------------------------------------
# Some empty queues are expected. Every queue empty is not - it means the
# queue details were not returned, and the portal would report every queue as
# unstaffed. Refuse to write that.

$withContent = @($exported | Where-Object { $_.agents.Count -gt 0 -or @($_.resourceAccounts).Count -gt 0 }).Count
if (@($exported).Count -gt 0 -and $withContent -eq 0) {
    throw ("All $(@($exported).Count) queues came back with no agents and no resource accounts. " +
           'The queue details were not returned, so nothing was written. The previous export is unchanged.')
}

# --- Phone numbers (ADR-0009) -------------------------------------------
# Every Teams phone number and who holds it, for the Phone Numbers report:
# unassigned numbers and numbers still assigned to people who have left.
# Paged like the queues. A failure here never stops the queue export - the
# portal reports the numbers as unavailable instead.
#
# Direct Routing numbers appear only once assigned; numbers held on the SBC
# but never assigned in Teams are not visible to Teams PowerShell.

Write-Host 'Reading phone numbers ...'
$numbers = @()
$numbersError = $null
try {
    $numberPage = 500
    $numberSkip = 0
    do {
        $page = @(Get-CsPhoneNumberAssignment -Top $numberPage -Skip $numberSkip -ErrorAction Stop)
        foreach ($n in $page) {
            $numbers += [ordered]@{
                number           = Get-Value -Object $n -Names @('TelephoneNumber')
                numberType       = ConvertTo-Text (Get-Value -Object $n -Names @('NumberType'))
                activationState  = ConvertTo-Text (Get-Value -Object $n -Names @('ActivationState'))
                assignmentStatus = ConvertTo-Text (Get-Value -Object $n -Names @('PstnAssignmentStatus'))
                capability       = (@(Get-Value -Object $n -Names @('Capability')) | Where-Object { $_ } | ForEach-Object { "$_" }) -join ', '
                city             = Get-Value -Object $n -Names @('City')
                country          = Get-Value -Object $n -Names @('IsoCountryCode')
                assignedTo       = ConvertTo-Text (Get-Value -Object $n -Names @('AssignedPstnTargetId'))
            }
        }
        $numberSkip += $numberPage
    } while ($page.Count -eq $numberPage -and $numberSkip -lt 100000)
    Write-Host "Found $($numbers.Count) phone number(s)."
} catch {
    $numbersError = $_.Exception.Message
    Write-Warning "Could not read phone numbers: $numbersError"
}

# --- Write --------------------------------------------------------------

$payload = [ordered]@{
    schemaVersion = 3
    exportedUtc   = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
    exportedBy    = "$env:USERDOMAIN\$env:USERNAME"
    authMode      = $Auth
    sourceCmdlet  = 'Get-CsCallQueue'
    queueCount    = @($exported).Count
    queues        = @($exported)
    numberCount   = @($numbers).Count
    numbersError  = $numbersError
    phoneNumbers  = @($numbers)
}

$outputDir = Split-Path -Parent $OutputPath
if ($outputDir -and -not (Test-Path -LiteralPath $outputDir)) {
    New-Item -ItemType Directory -Path $outputDir -Force | Out-Null
}

# Write beside the target and move into place, so the portal can never read a
# half-written file.
$temporary = "$OutputPath.tmp"
$payload | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $temporary -Encoding UTF8
Move-Item -LiteralPath $temporary -Destination $OutputPath -Force

Write-Host ''
Write-Host "Exported $(@($exported).Count) call queue(s) and $(@($numbers).Count) phone number(s) to $OutputPath"
Write-Host 'The portal picks this up on its next daily collection, or run:'
Write-Host '  python scripts\collect_now.py teams_voice'

Disconnect-MicrosoftTeams -ErrorAction SilentlyContinue | Out-Null
