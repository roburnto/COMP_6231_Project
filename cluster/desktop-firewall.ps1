<#
.SYNOPSIS
    Allows the cluster ports into node 1 on the Windows PC, from the other nodes only, and the
    Tailscale UDP ports that cluster/tailnet.yml publishes.

.DESCRIPTION
    Node 1 runs in Docker Desktop with cluster/published.yml, which publishes Cassandra, Ray and the
    board on the PC's address. This adds one inbound allow rule per port group, limited to the
    other nodes' addresses, in the group "COMP6231 BIXI cluster". Run it once in an elevated
    PowerShell, through -ExecutionPolicy Bypass, since Windows blocks unsigned scripts by default. Running it again replaces the rules, so add a node by running it with the new list.

.PARAMETER RemoteAddress
    Addresses of the other nodes. Default: node 3, the homelab VM. Add node 2 when it joins.

.PARAMETER Remove
    Removes every rule in the group instead.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\cluster\desktop-firewall.ps1
    powershell -ExecutionPolicy Bypass -File .\cluster\desktop-firewall.ps1 -RemoteAddress 192.168.0.210,<node2-lan-ip>
    powershell -ExecutionPolicy Bypass -File .\cluster\desktop-firewall.ps1 -Remove
#>
#Requires -RunAsAdministrator
param(
    [string[]]$RemoteAddress = @('192.168.0.210'),
    [switch]$Remove
)

$ErrorActionPreference = 'Stop'
$group = 'COMP6231 BIXI cluster'

Get-NetFirewallRule -Group $group -ErrorAction SilentlyContinue | Remove-NetFirewallRule
if ($Remove) {
    Write-Host "Removed the rules in '$group'."
    return
}

# The same ports cluster/published.yml publishes. Ray's sets are pinned in cluster/node.yml.
$rules = [ordered]@{
    'Cassandra internode'     = '7000'
    'Cassandra CQL'           = '9042'
    'Dispatch board'          = '8080'
    'Ray dashboard'           = '8265'
    'Ray GCS'                 = '6379'
    'Ray node managers'       = '6380-6382'
    'Ray object managers'     = '8076-8078'
    'Ray metrics'             = '8090-8092'
    'Ray agents'              = '52365-52373'
    'Ray workers'             = '10002-10091'
}

foreach ($name in $rules.Keys) {
    New-NetFirewallRule -DisplayName "$group - $name" -Group $group -Direction Inbound `
        -Action Allow -Protocol TCP -LocalPort ($rules[$name] -split ',') `
        -RemoteAddress $RemoteAddress -Profile Any | Out-Null
}
# Tailscale's fixed UDP ports from cluster/tailnet.yml (41640 + node number), so nodes on the
# tailnet connect directly instead of through a relay. Any address may try, as with Tailscale itself.
New-NetFirewallRule -DisplayName "$group - Tailscale direct" -Group $group -Direction Inbound `
    -Action Allow -Protocol UDP -LocalPort '41641-41649' -Profile Any | Out-Null
Write-Host "Allowed $($rules.Count) port groups from $($RemoteAddress -join ', '), and Tailscale's UDP ports, in '$group'."
