# The VM's SYSTEM tasks (Part J3, DR-64): what register.ps1 does, so a test can run each piece (and the
# whole run, Invoke-ArkRegister) with Task Scheduler's cmdlets replaced. Loaded by register.ps1 after
# common.ps1; never copied into the task folder (the tasks run vm.ps1 and common.ps1 alone).
#
# Each change goes through Invoke-Change and each read of Task Scheduler through Read-State, so
# register.ps1 -WhatIf prints every step and runs none.
#
# register.ps1 runs elevated, so it starts no program from the checkout or the user's environment (the
# second review of J3, C1 and M-a): no git, no Python, nothing found by name on PATH. What it registers
# was prepared by the daily account, unelevated (`python -m action_agent register-prepare`, which also
# prints the checkout's git state); here that file is read as data, every value checked, shown, and copied
# only once confirmed.

# What the task folder may hold: the copy, its settings, the registration's record, the tasks' results,
# the run lock (SYSTEM's and the Administrators' alone), an older copy's lock moved aside (J3's third review, L4).
$script:TaskFiles = '^(vm\.ps1|common\.ps1|config\.json|registered\.json|run\.lock(\.[0-9a-f]{16})?|last-(state|start|stop|rebuild)\.json(\.new)?)$'
$script:SystemSid = 'S-1-5-18'
$script:AdminsSid = 'S-1-5-32-544'
# A person's account of this machine or its domain (or a Microsoft Entra one): the tasks are for one.
$script:UserSidPattern = '^S-1-(5-21|12-1)(-\d+){4}$'

function Get-ArkUserSid {
    # This run's own account (the token's user): whose prepared registration is read when neither -User
    # nor -Prepared names another.
    return [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
}

function Get-ArkTaskSpecs($C, [string]$UserSid) {
    # The four tasks as data: each runs the copy in the task folder as SYSTEM, `vm.ps1 -Action <A> -Task`,
    # with nothing left for a caller to fill in (no argument placeholder); one run at a time, a time limit of its own;
    # its security descriptor: owned by the Administrators (an owner may always change who may do what),
    # SYSTEM and the Administrators full control, the daily account read and run alone (GRGX: never write,
    # delete, change permissions or owner). $UserSid is the prepared file's account, never the elevated token's.
    if ($UserSid -notmatch $script:UserSidPattern) {
        throw "the tasks are for a person's account of this machine or its domain, not $($UserSid): prepare the registration as your daily account (python -m action_agent register-prepare)"
    }
    # Windows PowerShell from the System folder as Windows names it, never from %SystemRoot% or %windir%,
    # which the environment of the window that registers could set (J3's third review, M1).
    $shell = [IO.Path]::Combine([Environment]::GetFolderPath('System'), 'WindowsPowerShell\v1.0\powershell.exe')
    $copy = [IO.Path]::Combine($C.task_dir, 'vm.ps1')
    foreach ($action in @('State', 'Start', 'Stop', 'Rebuild')) {
        $key = $action.ToLower()
        [pscustomobject]@{
            action    = $key
            name      = "$($C.tasks.$key)"
            path      = "$($C.task_path)"
            execute   = $shell
            arguments = "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$copy`" -Action $action -Task"
            minutes   = [int]$C.task_minutes.$key
            sddl      = "O:BAD:P(A;;FA;;;SY)(A;;FA;;;BA)(A;;GRGX;;;$UserSid)"
        }
    }
}

function Get-ArkTaskSdProblems([string]$Sddl, [string]$UserSid) {
    # What a task's security descriptor (as Task Scheduler reads it back) grants beyond the plan, as
    # words; none: SYSTEM and the Administrators alone may change the task, the user may run it (an
    # execute right) and change nothing (none of $script:WriteRights: write, delete, permissions, owner);
    # its owner, where Task Scheduler gives it back, SYSTEM or the Administrators (an owner may always
    # rewrite the access list).
    $out = @()
    try { $sd = New-Object Security.AccessControl.RawSecurityDescriptor($Sddl) } catch { return @("unreadable ($Sddl)") }
    if ($null -ne $sd.Owner -and $sd.Owner.Value -notin @($script:SystemSid, $script:AdminsSid)) { $out += "it is owned by $($sd.Owner.Value)" }
    if ($null -eq $sd.DiscretionaryAcl) { return @('no access list at all (everyone could change it)') }
    $userRun = $false
    foreach ($ace in $sd.DiscretionaryAcl) {
        if ("$($ace.AceType)" -ne 'AccessAllowed') { continue }
        $sid = $ace.SecurityIdentifier.Value
        if ($sid -in @($script:SystemSid, $script:AdminsSid)) { continue }
        $mask = [int64]$ace.AccessMask
        if ($sid -ne $UserSid) { $out += "it grants $sid ($('0x{0:X}' -f $mask))"; continue }
        if ($mask -band $script:WriteRights) { $out += "it lets you change it ($('0x{0:X}' -f $mask))" }
        if ($mask -band 0x20000020) { $userRun = $true }
    }
    if (-not $userRun) { $out += 'it does not let you run it' }
    return $out
}

function Get-ArkTaskItemProblems($C) {
    # Anything in the task folder an administrator did not put there, as words: a link, a folder, a name
    # this setup does not write, an owner other than SYSTEM or the Administrators, or another account
    # able to change it (Get-ArkUntrusted). Register refuses to go on over any of them.
    $out = @()
    if (-not $script:Plan -and (Test-Path -LiteralPath $C.task_dir)) {
        foreach ($it in @(Get-ChildItem -LiteralPath $C.task_dir -Force)) {
            if ($it.Attributes -band [IO.FileAttributes]::ReparsePoint) { $out += "$($it.Name) is a link"; continue }
            if ($it.PSIsContainer) { $out += "$($it.Name) is a folder"; continue }
            if ($it.Name -notmatch $script:TaskFiles) { $out += "$($it.Name) is not a file this setup writes"; continue }
            $bad = @(Get-ArkUntrusted (Get-Acl -LiteralPath $it.FullName) @($script:SystemSid, $script:AdminsSid))
            if ($bad.Count) { $out += "$($it.Name) may be changed by $($bad -join ', ')" }
        }
    }
    return $out
}

function Get-ArkTaskFolders($C) {
    # The folders the tasks' copy sits in, from the top (J3's third review, M2): <ProgramData>\pda-action-agent,
    # its <vm_name> folder (the VM's folder too, by default) and the task folder, all on the system drive.
    $root = Get-ArkTaskRoot
    return @($root, [IO.Path]::Combine($root, "$($C.vm_name)"), $C.task_dir)
}

function Set-ArkTaskFolder($C, [string]$ReaderSid) {
    # The task folder, <ProgramData>\pda-action-agent\<vm_name>\task on the system drive (J3's third review,
    # M2), and the two folders above it: SYSTEM and the Administrators may change them, the daily account
    # ($ReaderSid, the prepared file's: it reads the tasks' results) may only read them (New-ArkFolderAcl),
    # inheriting nothing, owned by the Administrators. A folder already there must pass Assert-ArkFolder in
    # full (no account but SYSTEM and the Administrators owns or may change it: one a user made first is
    # refused), and nothing in the task folder may be what an administrator did not make. One made here is
    # locked before the next is made in it.
    if ("$($C.task_dir)" -ine [IO.Path]::Combine((Get-ArkTaskRoot), "$($C.vm_name)", 'task')) { throw "$($C.task_dir) is not where the tasks' copy goes" }
    Invoke-Change "make $(ConvertTo-ArkPrintable $C.task_dir) and the folders above it: SYSTEM and the Administrators may change them, your daily account only reads them, inheriting nothing, refusing a link or anything an administrator did not put there" {
        foreach ($dir in (Get-ArkTaskFolders $C)) {
            Assert-ArkFolder $dir -Vm:(Test-ArkVmFolder $C $dir)
            if ($dir -eq $C.task_dir) {
                $bad = @(Get-ArkTaskItemProblems $C)
                if ($bad.Count) { throw "$($C.task_dir) holds what an administrator did not put there ($($bad -join '; ')): nothing registered. Look at it, remove it as administrator, then run this again" }
            }
            if (Test-Path -LiteralPath $dir) { continue }
            # Made with its permissions and owner already set (J3's fourth review, L1): never a moment with
            # ProgramData's, which let every user make files in it.
            $acl = New-ArkFolderAcl $ReaderSid
            $acl.SetOwner((New-Object Security.Principal.SecurityIdentifier($script:AdminsSid)))
            New-ArkLockedFolder $dir $acl
            Assert-ArkFolder $dir -Vm:(Test-ArkVmFolder $C $dir)
        }
        # The task folder's own permissions, set again on every registration (the daily account named now).
        $acl = New-ArkFolderAcl $ReaderSid
        $acl.SetOwner((New-Object Security.Principal.SecurityIdentifier($script:AdminsSid)))
        Set-Acl -LiteralPath $C.task_dir -AclObject $acl
        Assert-ArkFolder $C.task_dir
    }
}

function Write-ArkTaskFile($C, [string]$Name, [byte[]]$Bytes) {
    # One file of the task folder, written as administrator: what was there goes through Remove-ArkPath.
    if ($Name -notmatch $script:TaskFiles) { throw "$Name is not a file of the task folder" }
    if (-not $script:Plan) {
        Assert-ArkFolder $C.task_dir
        $path = [IO.Path]::Combine($C.task_dir, $Name)
        Remove-ArkPath $C $path -File
        [IO.File]::WriteAllBytes($path, $Bytes)
    }
}

function Get-ArkTaskCopy($P) {
    # What register.ps1 is about to copy, read once: vm.ps1 and common.ps1 as the checkout has them now,
    # and config.json as the prepared file's very text. Each must be what the daily account saw when it
    # prepared the registration (the SHA-256 it recorded and printed); a script changed since stops it.
    # The comparison the user confirms and the copy written are these very bytes, so a file changed after
    # the question changes nothing.
    $out = [ordered]@{}
    foreach ($name in @('vm.ps1', 'common.ps1')) { $out[$name] = [IO.File]::ReadAllBytes([IO.Path]::Combine($script:Here, $name)) }
    $out['config.json'] = $P.bytes
    $differ = @(@($out.Keys) | Where-Object { (Get-Sha256Hex $out[$_]) -ne $P.files.$_ })
    if ($differ.Count) {
        Stop-Here ("$($differ -join ' and ') in the checkout differ from what was prepared (their SHA-256 changed since " +
                   "python -m action_agent register-prepare): nothing copied or registered. Prepare again as your daily account, " +
                   "check its git state, then run this again")
    }
    return $out
}

function Copy-ArkTaskFiles($C, $Copy) {
    # The copy the tasks run (Get-ArkTaskCopy's bytes): a change to any of them reaches the tasks only by
    # registering again. Their SHA-256 go in registered.json, which the controller compares with the
    # checkout's.
    Invoke-Change "copy vm.ps1 and common.ps1 into $($C.task_dir), with the prepared settings (config.json)" {
        $script:Copied = [ordered]@{}
        foreach ($name in @($Copy.Keys)) {
            Write-ArkTaskFile $C $name $Copy[$name]
            $script:Copied[$name] = Get-Sha256Hex $Copy[$name]
        }
    }
}

# --- The prepared registration (the second review of J3, C1, M-a, M-b) -------------------------------------
# The daily account's `python -m action_agent register-prepare` wrote it, unelevated: config.json's very
# text, the account's name and SID, its seed staging folder, the SHA-256 of vm.ps1, common.ps1 and
# config.json. It is read here as data alone (.NET's file read and ConvertFrom-Json: no program started,
# nothing compiled), every value checked against the rules of pda/settings.py and action_agent/config.py
# (Test-ArkPrepared), and a value that fails stops the run before anything is shown as acceptable.

$script:PreparedFormat = 'personal-data-ark/vm-registration/1'
$script:PreparedName = 'registration.json'
$script:PreparedMax = 262144
$script:ProfileList = 'SOFTWARE\Microsoft\Windows NT\CurrentVersion\ProfileList'
# An account's name as Windows writes it (DOMAIN\name): no control character, none Windows refuses in one.
$script:AccountPattern = '^[^\x00-\x1f\\/"\[\]:;|=,+*?<>@]{1,64}\\[^\x00-\x1f\\/"\[\]:;|=,+*?<>@]{1,104}$'
$script:PrepKeys = 'account,config,files,format,prepared,seed_staging'
# action_agent/config.py as_json, its keys in order.
$script:ConfigKeys = 'vm_name,switch_name,hostname,subnet,prefix,host_address,vm_address,proxy_port,agent_port,door_port,memory_gb,cpus,disk_gb,vm_dir,release,match,project,refuse,adapter,release_version,port_acls,firewall,firewall_group,marker,disk,seed_iso,stage,vm_files,boot_iso,boot_iso_hash,agent_key,integration_off,signer_fingerprint,signer_key_url,task_dir,task_path,tasks,task_minutes,seed_staging,seed_limits'
# pda/settings.py TAKEN_NETWORKS (the networks a typical machine already uses), as numbers: four octets
# and a prefix length.
$script:TakenNetworks = @(@(192, 168, 0, 0, 23), @(172, 16, 0, 0, 12), @(192, 168, 65, 0, 24), @(100, 64, 0, 0, 10), @(10, 0, 0, 0, 24))
$script:NeverPorts = @(5432, 11434)

function Get-ArkProfilePath([string]$Sid) {
    # That account's profile folder as the registry's ProfileList names it (never this run's own
    # %USERPROFILE% or %LOCALAPPDATA%), or $null.
    if ($Sid -notmatch $script:UserSidPattern) { return $null }
    try {
        $key = [Microsoft.Win32.Registry]::LocalMachine.OpenSubKey("$($script:ProfileList)\$Sid")
        if ($null -eq $key) { return $null }
        try { $path = "$($key.GetValue('ProfileImagePath'))" } finally { $key.Close() }
        if (-not $path) { return $null }
        return (Get-FullPath $path)
    } catch { return $null }
}

function Get-ArkProfileFolders {
    # Every profile folder ProfileList names, and the folder profiles are made in (ProfilesDirectory).
    $out = @()
    try {
        $list = [Microsoft.Win32.Registry]::LocalMachine.OpenSubKey($script:ProfileList)
        try {
            foreach ($name in $list.GetSubKeyNames()) {
                $key = $list.OpenSubKey($name)
                if ($null -eq $key) { continue }
                try { $path = "$($key.GetValue('ProfileImagePath'))" } finally { $key.Close() }
                if ($path) { $out += (Get-FullPath $path) }
            }
            $dir = "$($list.GetValue('ProfilesDirectory'))"
            if ($dir) { $out += (Get-FullPath $dir) }
        } finally { $list.Close() }
    } catch { }
    return $out
}

function Get-ArkSystemFolders {
    # Windows' own folders and the programs' (as Windows names them, not as an environment variable says).
    return @(@([Environment]::GetFolderPath('Windows'), [Environment]::GetFolderPath('System'),
               [Environment]::GetFolderPath('ProgramFiles'), [Environment]::GetFolderPath('ProgramFilesX86')) |
             Where-Object { $_ } | ForEach-Object { Get-FullPath $_ })
}

function ConvertTo-ArkAccountSid([string]$Name) {
    # The SID Windows gives that account's name, or $null.
    try { return ([Security.Principal.NTAccount]::new($Name)).Translate([Security.Principal.SecurityIdentifier]).Value } catch { return $null }
}

function Test-ArkInside([string]$Path, [string]$Folder) {
    # Whether $Path is $Folder or inside it (both full paths; case does not count).
    $p = $Path.TrimEnd('\'); $f = $Folder.TrimEnd('\')
    return ($p -ieq $f -or $p.StartsWith("$f\", [StringComparison]::OrdinalIgnoreCase))
}

function Test-ArkPrintableText([string]$Text) {
    # Whether $Text carries nothing a terminal could act on or a reader could not see (J3's third review,
    # L3): no control character (\p{Cc}), no format character (\p{Cf}: bidi overrides, zero-width ones, a
    # tag character past U+FFFF), no line or paragraph separator, no lone half of a surrogate pair.
    $bad = @([Globalization.UnicodeCategory]::Control, [Globalization.UnicodeCategory]::Format,
             [Globalization.UnicodeCategory]::LineSeparator, [Globalization.UnicodeCategory]::ParagraphSeparator,
             [Globalization.UnicodeCategory]::Surrogate)
    $i = 0
    while ($i -lt $Text.Length) {
        $pair = [char]::IsHighSurrogate($Text[$i]) -and $i + 1 -lt $Text.Length -and [char]::IsLowSurrogate($Text[$i + 1])
        if ([Globalization.CharUnicodeInfo]::GetUnicodeCategory($Text, $i) -in $bad) { return $false }
        $i += $(if ($pair) { 2 } else { 1 })
    }
    return $true
}

function Test-ArkPlainFolder($Value) {
    # pda/settings.py _plain_windows_folder: a drive letter, then at least two folders (never a drive's
    # root or a folder right under it), each a plain name (no character Windows refuses or reads as a
    # separator, a drive or a wildcard; not ending in a dot or a space, which refuses . and .. too), so no /
    # and no doubled \; at most 200 characters; its own full path.
    if ($Value -isnot [string] -or $Value.Length -gt 200 -or $Value -notmatch '^[A-Za-z]:\\' -or -not (Test-ArkPrintableText $Value)) { return $false }
    $parts = $Value.Substring(3).Split('\')
    if ($parts.Count -lt 2) { return $false }
    foreach ($part in $parts) { if ($part -cnotmatch '^[^\\/:*?"<>|\x00-\x1f]*[^\\/:*?"<>|\x00-\x1f. ]$') { return $false } }
    try { return ([IO.Path]::GetFullPath($Value) -ceq $Value) } catch { return $false }
}

function Test-ArkWhole($Value, [int64]$Low, [int64]$High) {
    return (($Value -is [int] -or $Value -is [long]) -and $Value -ge $Low -and $Value -le $High)
}

function ConvertTo-ArkIp([double]$Number) {
    $b = [BitConverter]::GetBytes([uint32]$Number)
    [Array]::Reverse($b)
    return ([Net.IPAddress]::new($b)).ToString()
}

function Get-ArkSubnetProblems($C) {
    # The VM's subnet as pda/settings.py vm_subnet takes it: an IPv4 network written as its own address
    # (no leading zero), /24 to /30, in a private range (RFC 1918's), clear of the networks a typical
    # machine already uses; this machine's address on it the first, the VM's the second.
    $s = "$($C.subnet)"
    $octet = '(0|[1-9]\d{0,2})'
    if ($s -cnotmatch "^$octet\.$octet\.$octet\.$octet/(\d{1,2})$") { return @('subnet: not an IPv4 network') }
    $o = @(1..4 | ForEach-Object { [int]$Matches[$_] })
    $len = [int]$Matches[5]
    if (@($o | Where-Object { $_ -gt 255 }).Count) { return @('subnet: not an IPv4 network') }
    if ($len -lt 24 -or $len -gt 30) { return @('subnet: not /24 to /30') }
    $out = @()
    $net = ConvertTo-Number ($o -join '.')
    $size = [math]::Pow(2, 32 - $len)
    if ($net % $size) { $out += 'subnet: not written as the network''s own address' }
    if (-not ($o[0] -eq 10 -or ($o[0] -eq 172 -and $o[1] -ge 16 -and $o[1] -le 31) -or ($o[0] -eq 192 -and $o[1] -eq 168))) {
        $out += 'subnet: not a private (RFC 1918) range'
    }
    foreach ($t in $script:TakenNetworks) {
        $tl = ConvertTo-Number ($t[0..3] -join '.'); $th = $tl + [math]::Pow(2, 32 - $t[4]) - 1
        if ($net -le $th -and $tl -le ($net + $size - 1)) { $out += "subnet: overlaps $($t[0..3] -join '.')/$($t[4]), which a typical machine already uses" }
    }
    if ($C.prefix -isnot [int] -or $C.prefix -ne $len) { $out += 'prefix: not the subnet''s' }
    if ("$($C.host_address)" -cne (ConvertTo-ArkIp ($net + 1))) { $out += 'host_address: not the subnet''s first address' }
    if ("$($C.vm_address)" -cne (ConvertTo-ArkIp ($net + 2))) { $out += 'vm_address: not the subnet''s second address' }
    return $out
}

function Get-ArkDerivedConfig($C) {
    # What action_agent/config.py as_json derives from the settings' values, made here again in its order:
    # every one of these in the prepared file must equal it (Test-ArkPrepared).
    $prefix = 'pda-action-agent'
    $dir = "$($C.vm_dir)"
    $hostCidr = "$($C.host_address)/32"
    $acls = @([ordered]@{ direction = 'Outbound'; action = 'Allow'; weight = 200; protocol = 'TCP'; remote = $hostCidr; remote_port = $C.proxy_port; stateful = $true; why = 'the VM to its proxy' },
              [ordered]@{ direction = 'Inbound'; action = 'Allow'; weight = 200; protocol = 'TCP'; remote = $hostCidr; local_port = $C.agent_port; stateful = $true; why = 'the host-side door to the agent' })
    foreach ($deny in @(@(10, '0.0.0.0/0'), @(9, '::/0'))) {
        foreach ($direction in @('Outbound', 'Inbound')) { $acls += [ordered]@{ direction = $direction; action = 'Deny'; weight = $deny[0]; remote = $deny[1]; why = 'anything else' } }
    }
    $group = "$prefix $($C.vm_name)"
    $port = [int]$C.proxy_port
    $vm = ConvertTo-Number "$($C.vm_address)"
    $first = 16777216.0; $last = 3758096383.0          # config.py UNICAST4: the unicast IPv4 space, as numbers
    $others = @()
    if ($vm -gt $first) { $others += "$(ConvertTo-ArkIp $first)-$(ConvertTo-ArkIp ($vm - 1))" }
    if ($vm -lt $last) { $others += "$(ConvertTo-ArkIp ($vm + 1))-$(ConvertTo-ArkIp $last)" }
    $v6 = '2000::/3,fc00::/7,fe80::/10,ff00::/8'   # privacy-check: allow (config.py IPV6_SOURCES: address-space boundaries, no one's address)
    $rule = { param($name, $action, $protocol, $local_port, $remote, $local) [ordered]@{ name = "$group $name"; action = $action; protocol = $protocol; local_port = $local_port; remote = $remote; local = $local } }
    $numbers = & $rule 'protocol blocked' 'Block' 'Numbers' 'Any' 'Any' 'Any'
    $numbers.protocols = @(1..255 | Where-Object { $_ -notin @(1, 6, 17) })
    $firewall = @((& $rule 'proxy' 'Allow' 'TCP' "$port" "$($C.vm_address)/32" $hostCidr),
                  (& $rule 'tcp blocked' 'Block' 'TCP' "1-$($port - 1),$($port + 1)-65535" 'Any' 'Any'),
                  (& $rule 'anything from others blocked' 'Block' 'Any' 'Any' ($others -join ',') 'Any'),
                  (& $rule 'udp blocked' 'Block' 'UDP' 'Any' 'Any' 'Any'),
                  (& $rule 'icmp blocked' 'Block' 'ICMPv4' 'Any' 'Any' 'Any'),
                  $numbers,
                  (& $rule 'ipv6 blocked' 'Block' 'Any' 'Any' $v6 'Any'))
    $fingerprint = '843938DF228D22F7B3742BC0D94AA3F0EFE21092'
    return [ordered]@{
        adapter = "vEthernet ($($C.switch_name))"
        release_version = "$($C.release)".TrimEnd('/').Split('/')[-1]
        port_acls = $acls
        firewall = $firewall
        firewall_group = $group
        marker = "$prefix (made by the Ark's build.ps1 for the settings' vm_name $($C.vm_name)); do not edit"
        disk = "$dir\disk.vhdx"; seed_iso = "$dir\seed.iso"; stage = "$dir\seed"; vm_files = "$dir\$($C.vm_name)"
        boot_iso = "$dir\ubuntu-autoinstall.iso"; boot_iso_hash = "$dir\ubuntu-autoinstall.iso.sha256"; agent_key = "$dir\agent.key"
        integration_off = @([ordered]@{ name = 'Guest Service Interface'; id = '6C09BB55-D683-4DA0-8931-C9BF705F6480' },
                            [ordered]@{ name = 'Key-Value Pair Exchange'; id = '2A34B1C2-FD73-4043-8A5B-DD2159BC743F' })
        signer_fingerprint = $fingerprint
        signer_key_url = "https://keyserver.ubuntu.com/pks/lookup?op=get&options=mr&search=0x$fingerprint"
        task_dir = [IO.Path]::Combine((Get-ArkTaskRoot), "$($C.vm_name)", 'task')
        task_path = "\$prefix\"
        tasks = [ordered]@{ state = "$($C.vm_name)-state"; start = "$($C.vm_name)-start"; stop = "$($C.vm_name)-stop"; rebuild = "$($C.vm_name)-rebuild" }
        task_minutes = [ordered]@{ state = 10; start = 15; stop = 15; rebuild = 120 }
        seed_limits = [ordered]@{ iso_min = 38912; iso_max = 8388608; manifest_max = 4096; format = 'personal-data-ark/vm-seed/1' }
    }
}

function Get-ArkConfigProblems($C, [string]$Profile) {
    # Every value of the prepared settings against the rules pda/settings.py and action_agent/config.py
    # apply, and the rest of the file against what config.py derives from them: the problems, as words.
    $out = @()
    $keys = @($C.PSObject.Properties | ForEach-Object { $_.Name }) -join ','
    if ($keys -cne $script:ConfigKeys) { return @('config: not the settings vm-config gives (its keys differ)') }
    foreach ($k in @('vm_name', 'switch_name', 'hostname')) {
        if ($C.$k -isnot [string] -or $C.$k -cnotmatch '^[a-z][a-z0-9-]{2,39}$') { $out += "$($k): must be 3 to 40 lower-case letters, digits or '-', starting with a letter" }
    }
    if ($out.Count) { return $out }
    $out += @(Get-ArkSubnetProblems $C)
    $ports = @()
    foreach ($k in @('proxy_port', 'agent_port', 'door_port')) {
        if (-not (Test-ArkWhole $C.$k 1024 65535) -or $C.$k -in $script:NeverPorts) { $out += "$($k): must be a port from 1024 to 65535, not 5432 or 11434" }
        $ports += $C.$k
    }
    if (@($ports | Select-Object -Unique).Count -ne 3) { $out += 'proxy_port, agent_port and door_port must all differ' }
    foreach ($k in @(@('memory_gb', 2, 64), @('cpus', 1, 16), @('disk_gb', 20, 512))) {
        if (-not (Test-ArkWhole $C.($k[0]) $k[1] $k[2])) { $out += "$($k[0]): must be a whole number from $($k[1]) to $($k[2])" }
    }
    $out += @(Get-ArkVmDirProblems $C.vm_dir)
    if ($C.release -isnot [string] -or $C.release -cnotmatch '^https://[a-z0-9.-]+(/[A-Za-z0-9._~-]+)*/\d{2}\.\d{2}(\.\d{1,2})?$') { $out += 'release: not an https address of a release''s folder' }
    if ($C.match -isnot [string] -or $C.match -cnotmatch '^[A-Za-z0-9._-]{4,80}\.iso$') { $out += 'match: not the end of an ISO''s name' }
    if ($C.project -isnot [string] -or $C.project -cnotmatch '^[a-z0-9][a-z0-9_-]{0,62}$') { $out += 'project: not a compose project''s name' }
    $refuse = @($C.refuse)
    $parsed = $null
    if ($refuse.Count -gt 16 -or @($refuse | Where-Object { $_ -isnot [string] -or $_ -cnotmatch '^([0-9A-Fa-f:.]{2,45})(/\d{1,3})?$' -or -not [Net.IPAddress]::TryParse($Matches[1], [ref]$parsed) }).Count) {
        $out += 'refuse: not a list of at most 16 addresses or networks'
    }
    $out += @(Get-ArkStagingProblems $C.seed_staging $Profile $C.vm_name)
    if ($out.Count) { return $out }
    $want = Get-ArkDerivedConfig $C
    foreach ($k in @($want.Keys)) {
        $a = ConvertTo-Json -InputObject $C.$k -Depth 6 -Compress
        $b = ConvertTo-Json -InputObject $want[$k] -Depth 6 -Compress
        if ($a -cne $b) { $out += "$($k): not what the settings give (vm-config)" }
    }
    return $out
}

function Get-ArkVmDirProblems($Dir) {
    # vm_dir: a plain full path (Test-ArkPlainFolder) outside Windows' and the programs' folders and
    # outside every account's profile (ProfileList, and the folder profiles are made in).
    if (-not (Test-ArkPlainFolder $Dir)) {
        return @('vm_dir: must be a full path at least two folders deep, with no . or .. part, no part ending in a dot or a space, no / or doubled \')
    }
    foreach ($f in @(Get-ArkSystemFolders)) { if (Test-ArkInside $Dir $f) { return @("vm_dir: is in $f, a folder of Windows or of the programs") } }
    foreach ($f in @(Get-ArkProfileFolders)) { if (Test-ArkInside $Dir $f) { return @("vm_dir: is in $f, an account's profile") } }
    $copy = Get-FullPath $script:Repo
    if ((Test-ArkInside $Dir $copy) -or (Test-ArkInside $copy $Dir)) { return @("vm_dir: holds or is in $copy, the scripts' own copy") }
    return @()
}

function Get-ArkStagingProblems($Dir, [string]$Profile, [string]$VmName) {
    # The seed staging folder: a plain full path in the daily account's own profile (as ProfileList names
    # it for the prepared SID), ending pda-action-agent\<vm_name>\seed-staging.
    if (-not (Test-ArkPlainFolder $Dir)) { return @('seed_staging: not a plain full path') }
    if (-not $Profile -or -not (Test-ArkInside $Dir $Profile) -or $Dir.TrimEnd('\') -ieq $Profile.TrimEnd('\')) {
        return @('seed_staging: not in the daily account''s own profile folder')
    }
    if (-not $Dir.EndsWith("\pda-action-agent\$VmName\seed-staging", [StringComparison]::Ordinal)) { return @('seed_staging: not pda-action-agent\<vm_name>\seed-staging') }
    return @()
}

function Find-ArkPrepared([string]$User, [string]$Prepared) {
    # Where the prepared registration is, and whose it must be: -Prepared names the file; -User names the
    # daily account (its SID from its name, its profile from ProfileList, the file in its local application
    # data); neither: this run's own account. Returns the path and the SID the file must carry ($null: the
    # file's own, checked against its name).
    $sid = $null
    if ($User) {
        $sid = ConvertTo-ArkAccountSid $User
        if (-not $sid) { Stop-Here "no account named $(ConvertTo-ArkPrintable $User) here: name your daily account (-User <name>)" }
    } elseif (-not $Prepared) { $sid = Get-ArkUserSid }
    if ($Prepared) { return [pscustomobject]@{ path = (Get-FullPath $Prepared); sid = $sid } }
    $profile = Get-ArkProfilePath $sid
    if (-not $profile) { Stop-Here "the account $sid has no profile on this machine (ProfileList): name your daily account (-User <name>)" }
    return [pscustomobject]@{ path = [IO.Path]::Combine($profile, 'AppData\Local\pda-action-agent', $script:PreparedName); sid = $sid }
}

function Get-ArkNames($Object) {
    # An object's property names, in ordinal order, joined by ','.
    $names = [string[]]@($Object.PSObject.Properties | ForEach-Object { $_.Name })
    [Array]::Sort($names, [StringComparer]::Ordinal)
    return ($names -join ',')
}

function Read-ArkDataFile([string]$Path, [int]$Max) {
    # A file the daily account wrote, read as bytes alone: a plain file (no link at it or at a folder above
    # it), at most $Max bytes. Throws its reason in words.
    $at = Get-FullPath $Path
    if (-not [IO.File]::Exists($at)) { throw "there is no $at" }
    while ($at) {
        if ([IO.File]::GetAttributes($at) -band [IO.FileAttributes]::ReparsePoint) { throw "$at is a link (a junction or symbolic link)" }
        $at = [IO.Path]::GetDirectoryName($at)
    }
    $info = [IO.FileInfo]::new($Path)
    if ($info.Length -gt $Max) { throw "$Path is larger than a prepared registration" }
    $bytes = [IO.File]::ReadAllBytes($Path)
    if ($bytes.Length -gt $Max) { throw "$Path is larger than a prepared registration" }
    return , $bytes
}

function Read-ArkPrepared($Where) {
    # The prepared registration: read, every value checked (any problem stops the run before a value is
    # shown as acceptable), returned with the account's profile and config.json's bytes.
    try { $bytes = Read-ArkDataFile $Where.path $script:PreparedMax } catch {
        Stop-Here ("no prepared registration to read ($($_.Exception.Message)): first, as your daily account in an ordinary " +
                   "window, run python -m action_agent register-prepare; then run this with -User <that account>")
    }
    $problems = @()
    try {
        $text = ([Text.UTF8Encoding]::new($false, $true)).GetString($bytes)
        $P = $text | ConvertFrom-Json
    } catch { Stop-Here "$($Where.path) is not a prepared registration (not JSON): nothing registered" }
    if ($P -isnot [Management.Automation.PSCustomObject] -or (Get-ArkNames $P) -cne $script:PrepKeys -or
        $P.format -cne $script:PreparedFormat) { Stop-Here "$($Where.path) is not a prepared registration of this setup: nothing registered" }
    $name = $P.account.name; $sid = $P.account.sid
    if ($sid -isnot [string] -or $sid -notmatch $script:UserSidPattern) { $problems += 'account.sid: not a person''s account of this machine or its domain' }
    if ($name -isnot [string] -or $name -cnotmatch $script:AccountPattern -or -not (Test-ArkPrintableText $name)) { $problems += 'account.name: not an account''s name (DOMAIN\name)' }
    elseif ($sid -is [string] -and (ConvertTo-ArkAccountSid $name) -ne $sid) { $problems += 'account: that name is not that SID''s on this machine' }
    if ($Where.sid -and $sid -ne $Where.sid) { $problems += 'account: not the account named (-User), or not this run''s own' }
    $profile = Get-ArkProfilePath "$sid"
    if (-not $profile) { $problems += 'account: it has no profile on this machine (ProfileList)' }
    $files = $P.files
    $fileKeys = if ($files -is [Management.Automation.PSCustomObject]) { Get-ArkNames $files } else { '' }
    if ($fileKeys -cne 'common.ps1,config.json,vm.ps1' -or @('vm.ps1', 'common.ps1', 'config.json' | Where-Object { "$($files.$_)" -cnotmatch '^[0-9a-f]{64}$' }).Count) {
        $problems += 'files: not the SHA-256 of vm.ps1, common.ps1 and config.json'
    }
    if ($P.config -isnot [string]) { Stop-Here "$($Where.path): its settings are not there: nothing registered" }
    $configBytes = ([Text.UTF8Encoding]::new($false)).GetBytes($P.config)
    if ($fileKeys -ceq 'common.ps1,config.json,vm.ps1' -and (Get-Sha256Hex $configBytes) -cne "$($files.'config.json')") { $problems += 'files: config.json''s SHA-256 is not its settings''' }
    try { $C = $P.config | ConvertFrom-Json } catch { $C = $null }
    if ($C -isnot [Management.Automation.PSCustomObject]) { $problems += 'config: not JSON' }
    else {
        $problems += @(Get-ArkConfigProblems $C $profile)
        if ("$($P.seed_staging)" -cne "$($C.seed_staging)") { $problems += 'seed_staging: not the settings''' }
    }
    if ($problems.Count) {
        Stop-Here ("$($Where.path) holds what this setup would not register, so nothing was shown as acceptable and nothing registered: " +
                   (($problems | ForEach-Object { ConvertTo-ArkPrintable $_ }) -join '; '))
    }
    return [pscustomobject]@{ path = $Where.path; name = $name; sid = $sid; profile = $profile; config = $C; bytes = $configBytes; files = $files; prepared = "$($P.prepared)" }
}

function Show-ArkPrepared($P) {
    # Every value the registration takes from the prepared file, checked: the account, its folders, the
    # VM's settings, and the SHA-256 the daily account saw (the ones register-prepare printed).
    $C = $P.config
    $show = { param($Text) ConvertTo-ArkPrintable "$Text" }
    Say "the prepared registration $(& $show $P.path) (prepared $(& $show $P.prepared)), every value checked:"
    Say "  the tasks are for the account $(& $show $P.name) ($(& $show $P.sid)), whose profile is $(& $show $P.profile)"
    Say "  the VM $($C.vm_name) on the switch $($C.switch_name) ($($C.subnet): this machine $($C.host_address), the VM $($C.vm_address)), hostname $($C.hostname)"
    Say "  ports: proxy $($C.proxy_port), agent $($C.agent_port), door $($C.door_port); $($C.cpus) vCPU, $($C.memory_gb) GB, a disk up to $($C.disk_gb) GB"
    Say "  its folder $(& $show $C.vm_dir); the tasks' copy in $(& $show $C.task_dir); its tasks in Task Scheduler's $($C.task_path)"
    Say "  a rebuild's seed staged in $(& $show $C.seed_staging); the image $($C.release) (*$($C.match)); the compose project $($C.project)"
    Say "  the proxy also refuses: $(if (@($C.refuse).Count) { @($C.refuse) -join ', ' } else { 'nothing more' })"
    foreach ($name in @('vm.ps1', 'common.ps1', 'config.json')) { Say "  SHA-256 of $($name) as prepared: $($P.files.$name)" }
}

# --- What a registration changes, shown before it is made (the review of J3, M1) ----------------------------
# The copy registered now against the one about to be, file by file, then a question (unless -Yes);
# -WhatIf shows it all and asks nothing.

function Read-ArkRegisteredFile($C, [string]$Name) {
    # That file of the copy registered now, as bytes; $null when there is none (or it is not a plain file,
    # which the registration refuses anyway: Get-ArkTaskItemProblems). A dry run that is not elevated (the
    # checkout's, J3's third review) reads nothing of the task folder: Show-ArkTaskChanges says so.
    if ($script:Plan -and -not (Test-Elevated)) { return $null }
    $path = [IO.Path]::Combine($C.task_dir, $Name)
    try {
        if (-not [IO.File]::Exists($path)) { return $null }
        if ([IO.File]::GetAttributes($path) -band [IO.FileAttributes]::ReparsePoint) { return $null }
        return , [IO.File]::ReadAllBytes($path)
    } catch { return $null }
}

function ConvertTo-ArkLines($Bytes) {
    # A file's text as lines (UTF-8; CRLF or LF; no empty line for the last line end).
    if ($null -eq $Bytes -or $Bytes.Length -eq 0) { return , [string[]]@() }
    $text = [Text.Encoding]::UTF8.GetString($Bytes).Replace("`r`n", "`n")
    if ($text.EndsWith("`n")) { $text = $text.Substring(0, $text.Length - 1) }
    return , [string[]]$text.Split("`n")
}

# What a terminal could take for something other than a character to show: control characters (C0, DEL,
# C1 with U+009B among them), format characters (bidi overrides and isolates, zero-width ones, the soft
# hyphen, the tag characters past U+FFFF), line and paragraph separators, a lone half of a surrogate pair,
# and a character this Windows does not know (a newer terminal may).
$script:Unprintable = @([Globalization.UnicodeCategory]::Control, [Globalization.UnicodeCategory]::Format,
                        [Globalization.UnicodeCategory]::LineSeparator, [Globalization.UnicodeCategory]::ParagraphSeparator,
                        [Globalization.UnicodeCategory]::Surrogate, [Globalization.UnicodeCategory]::OtherNotAssigned)

function ConvertTo-ArkPrintable([string]$Text) {
    # A line from a file, safe to print: each character of $script:Unprintable's kinds as '?' (a surrogate
    # pair weighed as the one character it makes).
    $out = [Text.StringBuilder]::new($Text.Length)
    $i = 0
    while ($i -lt $Text.Length) {
        $pair = [char]::IsHighSurrogate($Text[$i]) -and $i + 1 -lt $Text.Length -and [char]::IsLowSurrogate($Text[$i + 1])
        $kind = [Globalization.CharUnicodeInfo]::GetUnicodeCategory($Text, $i)
        $width = if ($pair) { 2 } else { 1 }
        if ($kind -in $script:Unprintable) { [void]$out.Append('?') } else { [void]$out.Append($Text, $i, $width) }
        $i += $width
    }
    return $out.ToString()
}

$script:DiffCells = 250000   # past this, the changed middle is shown as the old lines out and the new in

function Get-ArkLineDiff([string[]]$Old, [string[]]$New) {
    # The lines taken out ('-' first) and put in ('+' first), in order: what both share at the start and at
    # the end is set aside, the middle compared line by line (the longest common subsequence).
    $n = $Old.Count; $m = $New.Count; $start = 0
    while ($start -lt $n -and $start -lt $m -and $Old[$start] -ceq $New[$start]) { $start++ }
    $endO = $n; $endN = $m
    while ($endO -gt $start -and $endN -gt $start -and $Old[$endO - 1] -ceq $New[$endN - 1]) { $endO--; $endN-- }
    $a = $endO - $start; $b = $endN - $start
    $out = [Collections.Generic.List[string]]::new()
    if ([int64]$a * $b -gt $script:DiffCells) {
        for ($i = $start; $i -lt $endO; $i++) { $out.Add('-' + $Old[$i]) }
        for ($j = $start; $j -lt $endN; $j++) { $out.Add('+' + $New[$j]) }
        return , $out.ToArray()
    }
    $w = $b + 1
    $L = [int[]]::new(($a + 1) * $w)
    for ($i = $a - 1; $i -ge 0; $i--) {
        for ($j = $b - 1; $j -ge 0; $j--) {
            if ($Old[$start + $i] -ceq $New[$start + $j]) { $L[$i * $w + $j] = $L[($i + 1) * $w + $j + 1] + 1 }
            else {
                $down = $L[($i + 1) * $w + $j]; $right = $L[$i * $w + $j + 1]
                $L[$i * $w + $j] = [Math]::Max($down, $right)
            }
        }
    }
    $i = 0; $j = 0
    while ($i -lt $a -and $j -lt $b) {
        if ($Old[$start + $i] -ceq $New[$start + $j]) { $i++; $j++ }
        elseif ($L[($i + 1) * $w + $j] -ge $L[$i * $w + $j + 1]) { $out.Add('-' + $Old[$start + $i]); $i++ }
        else { $out.Add('+' + $New[$start + $j]); $j++ }
    }
    while ($i -lt $a) { $out.Add('-' + $Old[$start + $i]); $i++ }
    while ($j -lt $b) { $out.Add('+' + $New[$start + $j]); $j++ }
    return , $out.ToArray()
}

function Show-ArkTaskChanges($C, $Copy, [switch]$ShowDiff) {
    # Per file, the SHA-256 of the copy registered now and of the one about to be; for one that changes,
    # the lines added and removed (and, with -ShowDiff, those lines, for the two scripts). Returns the
    # names of the files that change (all three at a first registration).
    $changed = @(); $scriptDiffs = $false
    $unread = $script:Plan -and -not (Test-Elevated)
    Say "what this registration copies for SYSTEM to run, against the copy registered now in $(ConvertTo-ArkPrintable $C.task_dir):"
    foreach ($name in @($Copy.Keys)) {
        $new = $Copy[$name]
        $newHash = Get-Sha256Hex $new
        $old = Read-ArkRegisteredFile $C $name
        if ($unread) {
            Say "  $($name): the copy registered now not read (a dry run not elevated); new SHA-256 $newHash"
            $changed += $name
            continue
        }
        if ($null -eq $old) {
            Say "  $($name): none registered now; new SHA-256 $newHash"
            $changed += $name
            continue
        }
        $oldHash = Get-Sha256Hex $old
        if ($oldHash -eq $newHash) { Say "  $($name): unchanged (SHA-256 $newHash)"; continue }
        $changed += $name
        $diff = Get-ArkLineDiff (ConvertTo-ArkLines $old) (ConvertTo-ArkLines $new)
        $added = @($diff | Where-Object { $_.StartsWith('+') }).Count
        $removed = $diff.Count - $added
        Say "  $($name): CHANGED, $added lines added and $removed removed; SHA-256 registered now $oldHash, new $newHash"
        if ($name -ne 'config.json') { $scriptDiffs = $true }
        if ($ShowDiff -and $name -ne 'config.json') {
            foreach ($line in $diff) { Write-Host "      $(ConvertTo-ArkPrintable $line)" }
        }
    }
    if ($scriptDiffs -and -not $ShowDiff) { Say '  (run it with -ShowDiff to see the scripts'' changed lines)' }
    return , [string[]]$changed
}

function Read-ArkAnswer([string]$Question) { return (Read-Host $Question) }

function Confirm-ArkRegistration([string[]]$Changed, [switch]$Yes) {
    # Whether to go on: -WhatIf asks nothing (it registers nothing); -Yes goes on without asking; else the
    # user types yes. No answer (a window that cannot ask) is a no.
    if ($script:Plan) { Say 'dry run (-WhatIf): nothing asked'; return $true }
    if ($Yes) { Say '-Yes: going on without asking'; return $true }
    $what = if ($Changed.Count) { "$($Changed -join ', ') change" } else { 'nothing changes' }
    try { $answer = Read-ArkAnswer "$what. Are these the SHA-256 register-prepare showed you, from a change you pulled, and should SYSTEM run this copy? Type yes to register" } catch { $answer = '' }
    return ("$answer".Trim() -in @('y', 'yes'))
}

function Confirm-ArkGoOn([string]$Question, [switch]$Yes) {
    # Whether to go on (build.ps1, J3's third review M3): a dry run asks nothing; -Yes goes on without asking;
    # else the user types yes. No answer is a no.
    if ($script:Plan) { Say 'dry run: nothing asked'; return $true }
    if ($Yes) { Say '-Yes: going on without asking'; return $true }
    try { $answer = Read-ArkAnswer $Question } catch { $answer = '' }
    return ("$answer".Trim() -in @('y', 'yes'))
}

# --- The fallback's group, left after upgrading (the review of J3, M3) ----------------------------------
$script:HyperVAdminsSid = 'S-1-5-32-578'

function Get-ArkHyperVAdminSids {
    # Who is in "Hyper-V Administrators", as far as a read shows: the local group's members, and this
    # run's own account when its token carries the group (a membership taken away counts until that
    # account signs out again). Reads only; never changes the group.
    $out = @()
    $me = [Security.Principal.WindowsIdentity]::GetCurrent()
    if (@($me.Groups | ForEach-Object { $_.Value }) -contains $script:HyperVAdminsSid) { $out += $me.User.Value }
    if (-not $script:Plan) {
        try { $out += @(Get-LocalGroupMember -SID $script:HyperVAdminsSid -ErrorAction Stop | ForEach-Object { "$($_.SID.Value)" }) } catch { }
    }
    return $out
}

function Write-ArkGroupWarning([string]$UserSid, [string]$Name) {
    # A warning when the daily account the tasks are for is still in that group (the fallback without
    # tasks): with the tasks the page needs it no more, and every program the account runs keeps its power.
    if (@(Get-ArkHyperVAdminSids) -notcontains $UserSid) { return $false }
    Say ("WARNING: the account $Name is in ""Hyper-V Administrators"" (the fallback without tasks): every program it runs can " +
         'still control every VM on this machine. With the tasks the page needs it no more: take it out, in this ' +
         "window opened as administrator: Remove-LocalGroupMember -SID $($script:HyperVAdminsSid) -Member '$Name' " +
         '(then that account signs out and in). This script never changes the group.')
    return $true
}

function Get-ArkTask($Spec) {
    # The task of that path and name, or $null: every task listed and matched, so "none" is an empty
    # list, never an error read as one (as Get-ArkVm). Any other error stops the script (Read-State).
    $found = @(Read-State { Get-ScheduledTask -ErrorAction Stop | Where-Object { $_.TaskPath -eq $Spec.path -and $_.TaskName -eq $Spec.name } } |
               Where-Object { $null -ne $_ })
    if ($found.Count) { return $found[0] }
    return $null
}

function Set-ArkTaskSecurity($Spec) {
    # The task's security descriptor, through Task Scheduler's own COM interface (the cmdlets set none).
    $service = New-Object -ComObject Schedule.Service
    $service.Connect()
    $service.GetFolder($Spec.path.TrimEnd('\')).GetTask($Spec.name).SetSecurityDescriptor($Spec.sddl, 0)
}

function Get-ArkTaskSecurity($Spec) {
    $service = New-Object -ComObject Schedule.Service
    $service.Connect()
    return $service.GetFolder($Spec.path.TrimEnd('\')).GetTask($Spec.name).GetSecurityDescriptor(5)   # the owner and the access list
}

function Register-ArkTasks($C, $Specs) {
    # Each task, made again from its data (one of that name this setup did not register stops it).
    foreach ($s in $Specs) {
        $old = Get-ArkTask $s
        if ($old -and "$($old.Description)" -ne $C.marker) {
            Stop-Here "a task $($s.path)$($s.name) is there that register.ps1 did not make for these settings: nothing registered over it"
        }
        Invoke-Change "register the task $($s.path)$($s.name): SYSTEM runs $($s.execute) $($s.arguments) (it takes no argument; one run at a time, at most $($s.minutes) minutes); your daily account may run it, not change it" {
            $action = New-ScheduledTaskAction -Execute $s.execute -Argument $s.arguments -WorkingDirectory $C.task_dir
            $principal = New-ScheduledTaskPrincipal -UserId $script:SystemSid -LogonType ServiceAccount -RunLevel Highest
            $settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes $s.minutes) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
            Register-ScheduledTask -TaskPath $s.path -TaskName $s.name -Action $action -Principal $principal -Settings $settings -Description $C.marker -Force | Out-Null
            Set-ArkTaskSecurity $s
        }
    }
}

function ConvertTo-ArkSid([string]$Account) {
    if ($Account -match '^S-1-') { return $Account }
    try { return (New-Object Security.Principal.NTAccount($Account)).Translate([Security.Principal.SecurityIdentifier]).Value } catch { return $Account }
}

function Test-ArkTasks($C, $Specs, [string]$UserSid) {
    # Each task read back as Task Scheduler holds it, against its data; the differences, as words.
    $out = @()
    foreach ($s in $Specs) {
        $t = Get-ArkTask $s
        if (-not $t) { $out += "$($s.name): not there"; continue }
        $acts = @($t.Actions)
        if ((ConvertTo-ArkSid "$($t.Principal.UserId)") -ne $script:SystemSid) { $out += "$($s.name): runs as $($t.Principal.UserId), not SYSTEM" }
        if ("$($t.Principal.LogonType)" -ne 'ServiceAccount' -or "$($t.Principal.RunLevel)" -ne 'Highest') { $out += "$($s.name): not a service account's run at the highest level" }
        if ($acts.Count -ne 1 -or "$($acts[0].Execute)" -ne $s.execute -or "$($acts[0].Arguments)" -cne $s.arguments) { $out += "$($s.name): its command is not the one registered" }
        if ("$($acts[0].Arguments)" -match '\$\(Arg') { $out += "$($s.name): its command takes an argument" }
        if (@($t.Triggers | Where-Object { $null -ne $_ }).Count) { $out += "$($s.name): it has a trigger" }
        if ("$($t.Description)" -ne $C.marker) { $out += "$($s.name): its description is not this setup's marker" }
        $sd = Read-State -AnyError { Get-ArkTaskSecurity $s }
        foreach ($p in @(Get-ArkTaskSdProblems "$sd" $UserSid)) { $out += "$($s.name): $p" }
        if ($sd -and "$sd" -notmatch '^O:') { Say "$($s.name): Task Scheduler gave no owner back, so its owner is not checked (DR-64)" }
    }
    return $out
}

function Write-ArkRegistered($C, [string]$UserSid, $Specs) {
    # The registration's record, written last (the controller takes the tasks as registered only once
    # it is there): when, for whom, the tasks' names, and the SHA-256 of what was copied.
    Invoke-Change "write $($C.task_dir)\registered.json: the copy's SHA-256, for the controller to compare with the repository's" {
        $data = [ordered]@{ format = 'personal-data-ark/vm-tasks/1'; registered = [DateTime]::UtcNow.ToString('yyyy-MM-ddTHH:mm:ssZ')
                            vm = $C.vm_name; user = $UserSid; task_path = $C.task_path
                            tasks = @($Specs | ForEach-Object { $_.name }); files = $script:Copied }
        Write-ArkTaskFile $C 'registered.json' ((New-Object Text.UTF8Encoding $false).GetBytes(($data | ConvertTo-Json -Depth 4)))
    }
}

function Unregister-ArkTasks($C, $Specs) {
    # Each task this setup registered (its description is the marker); one it did not make is left.
    foreach ($s in $Specs) {
        $t = Get-ArkTask $s
        if (-not $t -and -not $script:Plan) { continue }
        if ($t -and "$($t.Description)" -ne $C.marker) {
            Say "left the task $($s.path)$($s.name): register.ps1 did not make it for these settings"
            continue
        }
        Invoke-Change "unregister the task $($s.path)$($s.name)" {
            Unregister-ScheduledTask -TaskPath $s.path -TaskName $s.name -Confirm:$false
        }
    }
}

function Get-ArkMarkerPattern($C) {
    # This setup's marker for any vm_name: a task registered under settings changed since still carries it.
    return '^' + [regex]::Escape($C.marker).Replace([regex]::Escape($C.vm_name), '[a-z][a-z0-9-]{2,39}') + '$'
}

function Find-ArkMarkedTasks($C) {
    # Every task in the Ark's folder of Task Scheduler that register.ps1 made, whatever the settings' names
    # are now (the review of J3): its description is the marker, for any vm_name.
    $pattern = Get-ArkMarkerPattern $C
    return @(Read-State { Get-ScheduledTask -ErrorAction Stop | Where-Object { $_.TaskPath -eq $C.task_path -and "$($_.Description)" -cmatch $pattern } } |
             Where-Object { $null -ne $_ })
}

function Unregister-ArkMarkedTasks($C, $Specs, [switch]$All) {
    # -Remove: the tasks of the VM the prepared settings name (their description is its marker), listed,
    # then unregistered. Tasks this setup made for another VM name (another Ark setup, or settings changed
    # since) are listed and left, unless -All, which asks again. A task of the settings' names without the
    # marker is left. A dry run reads nothing, so it names the settings' four and says what it would look for.
    if ($script:Plan) {
        foreach ($s in $Specs) {
            Invoke-Change "unregister the task $($s.path)$($s.name)" { Unregister-ScheduledTask -TaskPath $s.path -TaskName $s.name -Confirm:$false }
        }
        $more = if ($All) { 'and, once you answer yes again, unregister them too' } else { 'and leave them (-All unregisters them too, once you answer yes again)' }
        Say "it would also list any task in $($C.task_path) this setup made for another VM name, $more"
        return
    }
    $found = @(Find-ArkMarkedTasks $C)
    $mine = @($found | Where-Object { "$($_.Description)" -ceq $C.marker })
    $others = @($found | Where-Object { "$($_.Description)" -cne $C.marker })
    if ($mine.Count) { Say "found in $($C.task_path), for the VM $($C.vm_name): $(($mine | ForEach-Object { $_.TaskName }) -join ', ')" }
    else { Say "no task in $($C.task_path) carries the marker of the VM $($C.vm_name)" }
    $targets = $mine
    if ($others.Count) {
        $names = ($others | ForEach-Object { $_.TaskName }) -join ', '
        Say "found in $($C.task_path), made by this setup for other VM names (another Ark setup, or settings changed since): $names"
        if (-not $All) { Say 'left: -Remove takes away the tasks of the prepared settings'' VM alone (-All takes these too, after asking)' }
        else {
            try { $answer = Read-ArkAnswer "Unregister also $names, the tasks of other VM names? Type yes to unregister them" } catch { $answer = '' }
            if ("$answer".Trim() -in @('y', 'yes')) { $targets += $others } else { Say "left: $names" }
        }
    }
    foreach ($t in $targets) {
        Invoke-Change "unregister the task $($t.TaskPath)$($t.TaskName)" { Unregister-ScheduledTask -TaskPath $t.TaskPath -TaskName $t.TaskName -Confirm:$false }
        $runs = "$(@($t.Actions)[0].Arguments)"
        if ($runs -match '-File "([^"]+)\\vm\.ps1"' -and (Get-FullPath $Matches[1]) -ne (Get-FullPath $C.task_dir)) {
            Say "its copy in $($Matches[1]) is not these settings' task folder, so it is left: remove it by hand as administrator, or prepare with those settings and run -Remove again"
        }
    }
    $pattern = Get-ArkMarkerPattern $C
    foreach ($s in $Specs) {
        $t = Get-ArkTask $s
        if ($t -and "$($t.Description)" -cnotmatch $pattern) { Say "left the task $($s.path)$($s.name): register.ps1 did not make it" }
    }
}

function Remove-ArkTaskCopy($C) {
    # The task folder and what this setup put in it (anything else there stops it: Remove-ArkPath -Only).
    Invoke-Change "remove $($C.task_dir) (the copy, its settings, the registration's record, the tasks' results)" {
        Remove-ArkPath $C $C.task_dir -Only $script:TaskFiles
    }
}

# --- The whole run (register.ps1) ---------------------------------------------------------------------------

function Invoke-ArkRegister([switch]$Remove, [switch]$Yes, [switch]$ShowDiff, [switch]$All, [string]$User = '', [string]$Prepared = '') {
    # register.ps1's steps in order. It runs no program: the settings, the account and the hashes come from
    # the prepared file (Read-ArkPrepared), the scripts' bytes from the checkout by a file read.
    if (-not $script:Plan -and -not (Test-Elevated)) {
        Stop-Here ('registering tasks that run as SYSTEM needs an administrator: in Windows PowerShell opened as administrator, ' +
                   'run powershell.exe -NoProfile -ExecutionPolicy Bypass -File <the administrator''s copy>\action_agent\vm\register.ps1 -User <your daily account>')
    }
    $P = Read-ArkPrepared (Find-ArkPrepared $User $Prepared)
    $C = $P.config
    try { $specs = @(Get-ArkTaskSpecs $C $P.sid) } catch { Stop-Here "$($_.Exception.Message)" }
    Show-ArkPrepared $P
    Say "  each task: SYSTEM runs $(ConvertTo-ArkPrintable $specs[0].execute) $(ConvertTo-ArkPrintable ($specs[0].arguments -replace '-Action State', '-Action <State|Start|Stop|Rebuild>'))"

    if ($Remove) {
        Unregister-ArkMarkedTasks $C $specs -All:$All
        Remove-ArkTaskCopy $C
        if ($script:Plan) {
            Say ("dry run (-WhatIf): nothing was unregistered or removed. Without -WhatIf it would unregister the tasks above and remove " +
                 "$($C.task_dir); the page would then fall back to vm.ps1 as you (start and stop need the Hyper-V Administrators group; no rebuild)")
            exit 0
        }
        Say 'removed: the page falls back to vm.ps1 as you (start and stop need the Hyper-V Administrators group; no rebuild)'
        exit 0
    }

    if (-not $script:Plan -and -not (Test-Path -LiteralPath $C.vm_dir -PathType Container)) {
        Stop-Here "no $(ConvertTo-ArkPrintable $C.vm_dir): run build.ps1 first (as administrator); it makes and locks the VM's folder"
    }
    if (-not $script:Plan) {
        # The VM's folder on a fixed local volume (J3's third review, M2; each task's run checks it again).
        $bad = @(Get-ArkVolumeProblems $C.vm_dir)
        if ($bad.Count) { Stop-Here "$(ConvertTo-ArkPrintable ($bad -join '; ')): nothing registered. Give action_agent.vm_dir a folder on a fixed local disk" }
    }
    [void](Write-ArkGroupWarning $P.sid $P.name)
    $copy = Get-ArkTaskCopy $P
    $changed = Show-ArkTaskChanges $C $copy -ShowDiff:$ShowDiff
    if (-not (Confirm-ArkRegistration $changed -Yes:$Yes)) {
        Stop-Here 'not confirmed: nothing copied or registered (the tasks, if any, still run the copy registered before)'
    }
    Set-ArkTaskFolder $C $P.sid
    Copy-ArkTaskFiles $C $copy
    try { Register-ArkTasks $C $specs } catch {
        $why = $_.Exception.Message
        Unregister-ArkTasks $C $specs
        Stop-Here "Task Scheduler refused a task or its security descriptor ($why), so all four were unregistered again"
    }
    if (-not $script:Plan) {
        $problems = @(Test-ArkTasks $C $specs $P.sid)
        if ($problems.Count) {
            Unregister-ArkTasks $C $specs
            Stop-Here ("a task read back is not as registered, so all four were unregistered again: " + ($problems -join '; '))
        }
    }
    Write-ArkRegistered $C $P.sid $specs
    if ($script:Plan) { Say 'dry run (-WhatIf): nothing was made, copied or registered'; exit 0 }
    Say "registered:$(($specs | ForEach-Object { $_.name }) -join ', '), for $(ConvertTo-ArkPrintable $P.name); the page's controller asks them by name (schtasks /Run) and reads their results in $(ConvertTo-ArkPrintable $C.task_dir)"
    Say "a rebuild's seed is staged by the controller in $(ConvertTo-ArkPrintable $C.seed_staging) and checked by the task before it is copied"
    [void](Write-ArkGroupWarning $P.sid $P.name)
}
