# The action agent

The part that acts in the world (fills a form, books a slot), in its own virtual machine, opening no route to the data store or the gateway (the gateway's side reaches it through a door on the host side), acting only after the user approves a card that shows exactly what it will do. Its gate and its VM build live here.

**Status:** stage J built (the VM, its wall, its proxy, the host-side door, the network check, and start, stop and rebuild from the page); stage K (the gate: an approval card for every action, reports worded by code) to come ([roadmap](../docs/roadmap.md)). Building and starting the VM needs you once, as administrator: [your checklist](#your-checklist) below. The decisions are DR-50 to DR-55 in [decisions.md](../docs/decisions.md).

## What is here

```
 the page (Domains) --/api/vm--> page's server  <==docker exec: python -m web vm-link==  controller --schtasks /Run--> SYSTEM task
                                                                                           (as you)        (<ProgramData>\pda-action-agent\<vm>\task\vm.ps1 -Task) --> Hyper-V
                                                                                           |
 this machine:  python -m action_agent host  =  proxy (switch address, proxy_port) + door (127.0.0.1, door_port) + controller
                                                  ^                                  |
                                                  | the VM's one way out             | this machine's one way in
                                                  |                                  v
 the VM (internal switch, no NAT, port ACLs):  apt, later the agent's browser    agent's listener (agent_port)
```

| File | What it is |
|---|---|
| `vm/build.ps1` | builds the VM, once, as administrator, from the administrator's copy alone (DR-50, DR-64), with the settings the daily account prepared: folder (its own ACL: SYSTEM and the Administrators change it, the daily account only reads it, DR-51), ISO (checked; the unattended copy's SHA-256 kept), switch (marked as this setup's), firewall, this machine's address on the switch, the VM with its seed, its marker, two integration services off and its port ACLs; `-DryRun` prints every change and makes none; `-Remove` takes away what carries this setup's marker |
| `vm/vm.ps1` | `-Action State\|Start\|Stop\|Rebuild` for the settings' VM alone, and only while it carries this setup's marker. Its copy in the task folder runs as SYSTEM for the page (`-Task`: settings from `config.json` beside it, no Python, its result in `last-<action>.json`, a rebuild's seed taken from your staging folder once checked); by hand from the repository, state, start and stop as a member of "Hyper-V Administrators"; elevated (a rebuild) from the administrator's copy alone |
| `vm/register.ps1` | once, as administrator, from the administrator's copy alone, after `register-prepare` (Part J3, DR-64): reads the prepared registration as data (no git, no Python), checks and shows every value, copies `vm.ps1` and `common.ps1` into `<ProgramData>\pda-action-agent\<vm_name>\task` (only SYSTEM and the Administrators may change it; the daily account reads it) and registers four SYSTEM tasks, `<vm_name>-state`, `-start`, `-stop`, `-rebuild` in Task Scheduler's `\pda-action-agent\`, with fixed arguments and a security descriptor letting the daily account run them, not change them; `-User` names the daily account; `-WhatIf` prints every step and runs none; `-Remove [-All]` unregisters them and removes the copy |
| `vm/tasks.ps1` | register.ps1's steps (every Task Scheduler call through `Invoke-Change` or `Read-State`; the prepared file's checks, which build.ps1 and a rebuild by hand use too; the whole run, `Invoke-ArkRegister`), for the tests |
| `vm/seed.ps1` | as you, for the controller: the rebuild's seed on a "cidata" disc (Windows' IMAPI2), in your staging folder |
| `vm/common.ps1` | what they share: every change through `Invoke-Change`, every read through `Read-State` (a dry run runs and reads nothing); every delete through `Remove-ArkPath`; a task's settings, its result file, the staged seed's check |
| `vm/user-data.tmpl` | the unattended install: a static address, no gateway, no DNS, the proxy for the installer and apt, one locked system account, no SSH server |
| `vm/netcheck.py` | the network check, inside the VM (DR-54): passes when only the proxy answers |
| `vm/vm_agent.py` | the agent's listener inside the VM: where the host-side door hands it work (stage J: `hello`, `netcheck`), for a request carrying the door's key alone |
| `config.py` | the settings as the scripts read them (`python -m action_agent vm-config`), and the wall's rules as data (DR-51) |
| `seed.py`, `bootiso.py` | the seed's user-data (with a new door-to-agent key each time, also kept in the VM's folder as `agent.key`), and the copy of the Ubuntu ISO that installs with nobody at the keyboard |
| `proxy.py` | the VM's one way out: the public web on 80 and 443, names looked up here, every address vetted (DR-52) |
| `door.py` | the host-side door: 127.0.0.1 alone, a token made at each start in `secrets/door.token`; it sends the VM's folder's key with every request to the agent (DR-53) |
| `controller.py` | start, stop and rebuild from the page, for the settings' VM alone (DR-55): through the SYSTEM tasks where registered, else `vm.ps1` with fixed command lines |
| `tasks.py` | the controller's side of the tasks (DR-64): `register-prepare` (as the daily account, never elevated: the registration register.ps1 reads, with the checkout's git state); asks a task by name and reads its result; stages a rebuild's seed (user-data with a new key, the ISO, `seed.json` with their SHA-256) in your own staging folder, `<LocalAppData>\pda-action-agent\<vm_name>\seed-staging`; says "register again" when the repository's scripts or settings differ from the copy's |

```
python -m action_agent vm-config            # the settings, the port ACLs and the firewall rules, as JSON
python -m action_agent register-prepare     # as your daily account: what register.ps1 registers (step 8)
python -m action_agent host                 # the host side; keep it running while the VM runs
python -m action_agent netcheck             # through the door: passes when only the proxy answers
```

The settings are `action_agent:` in [settings.example.yaml](../settings.example.yaml): the VM's name,
its switch, its subnet (this machine takes the first address, the VM the second), the three ports, the
memory, CPUs, disk, folder (by default `<ProgramData>\pda-action-agent\<vm_name>`), image, and this
home's public addresses for the proxy to refuse (`refuse_addresses`). The defaults collide with nothing
on a typical machine (not a home router's 192.168.0.x/1.x, not Docker's 172.16-31.x, not a tailnet's
100.64.x) nor with another Hyper-V setup's names; change one in your `settings.yaml` before the build,
not after. A second setup on the same machine needs its own `vm_name`, `switch_name` and `subnet`:
its firewall rules, folder and marker follow `vm_name`.

## Your checklist

**Before step 1's check** (the VM, its wall and its network check):

1. **Free about 6 GB of memory** (the VM is 6 GB fixed, 4 vCPU: stop another VM or close what you can
   for the build's runs) and **about 70 GB of disk** (a disk growing to 64 GB, a 3 GB Ubuntu Server
   ISO, slack) on the drive of `action_agent.vm_dir` (by default
   `C:\ProgramData\pda-action-agent\pda-action-agent`).
2. **This home's public address** (recommended): your router's status page shows it (the "WAN" or
   "Internet" address). Put it in `settings.yaml` under `action_agent:` as
   `refuse_addresses: [<that address>]` (or the provider's network it comes from, such as
   `<a.b.c>.0/24`, if it changes), so the VM cannot reach your router by it. Leave it `[]` if you do not
   know it; check with `.venv\Scripts\python -m pda.settings check`.
3. **Hyper-V on**, if it is not: in Windows PowerShell as administrator (a window opened as step 5 (b)
   says, signed in as the administrator, without a profile),
   `Enable-WindowsOptionalFeature -Online -FeatureName Microsoft-Hyper-V -All`, then restart.
4. **Start the host side** (an ordinary PowerShell window, in the repository's folder, left open):
   `.venv\Scripts\python -m action_agent host`. It waits for the switch's address, then serves the
   proxy (the installer reaches the web only through it), the door and the page's controller.
5. **The administrator's copy, then the build** (DR-64, J3's third and fourth reviews). Whatever runs elevated
   (`build.ps1`, `register.ps1`, `vm.ps1` by hand, and the Python `build.ps1` runs) runs only from a copy
   of the repository in a folder only SYSTEM and the Administrators may change, made by an
   administrator at the commit your daily account pulled: your checkout is a folder any program you
   run can write, so run elevated from it, the scripts stop before they load anything (they check
   their own folder and every folder up to the copy's root, everything directly in that root, every file
   and folder of the packages its Python imports, the files they load, the `.venv`, the Python it was
   made from and the folders above them). An elevated window is always opened **without a profile**
   (`-NoProfile`): the profile is a file your account can write, which a window opened with it runs as
   administrator.

   **Where the administrator's steps are done** ((b), (c), step 8 (2), and every other elevated command
   here): **signed in as the administrator**. Press Ctrl+Alt+Del, choose **Switch user**, sign in to the
   administrator's account, and open the elevated window there. Never from your daily account's session
   by "Run as different user": its password prompt is not on the secure desktop by default, and the
   window it opens sits on your daily account's desktop, where any program your daily account runs can
   read the password as you type it or type into that window. **If your only account is an
   administrator behind UAC prompts**, open the elevated window from that account, as below: good
   hygiene there, not a boundary (the end of this step).

   **(a) As your daily account, in an ordinary window**, in your checkout:

       .venv\Scripts\python -m action_agent register-prepare

   It writes what the build and the tasks are for (the settings, your account's name and SID, your
   staging folder, the scripts' SHA-256) into your own folder and prints them with the checkout's git
   state: **note the commit** it prints, and check it is the one you pulled (a remote-tracking branch
   holds it, nothing `CHANGED from that commit`) and that it is on GitHub: open
   `https://github.com/personal-data-ark/personal-data-ark/commit/<commit>` in a browser and check
   GitHub shows it on the branch you pulled. `<daily account>` below is the account it prints
   (`COMPUTER\name`).

   **(b) As administrator, once: the copy.** Signed in as the administrator (above), open the elevated
   window from an ordinary one of that account:

       Start-Process powershell.exe -Verb RunAs -ArgumentList '-NoProfile', '-ExecutionPolicy', 'Bypass'

   In it (`<commit>` as (a) printed it; the repository's address is the project's on GitHub, named here
   whole, never taken from your checkout, which any program you run can change; `<Python for all users>`
   the folder of a Python installed for all users, in Program Files, such as `C:\Program Files\Python312`:
   a per-user install in a profile is refused):

       $src = Join-Path ([Environment]::GetFolderPath('CommonApplicationData')) 'pda-action-agent-source'
       if (Test-Path -LiteralPath $src) { throw "$src exists: remove it (it may not be yours) and start again" }
       $sys = [Environment]::GetFolderPath('System')
       New-Item -ItemType Directory -Path $src -ErrorAction Stop | Out-Null
       & "$sys\icacls.exe" $src /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F'
       & "$sys\icacls.exe" $src /setowner '*S-1-5-32-544'
       $env:GIT_CONFIG_NOSYSTEM = '1'; $env:GIT_CONFIG_GLOBAL = 'NUL'
       $git = Join-Path ([Environment]::GetFolderPath('ProgramFiles')) 'Git\cmd\git.exe'
       & $git -c core.hooksPath=NUL clone --no-checkout https://github.com/personal-data-ark/personal-data-ark.git $src
       & $git -C $src -c core.hooksPath=NUL checkout --detach <commit>
       & $git -C $src rev-parse HEAD
       & '<Python for all users>\python.exe' -m venv "$src\.venv"
       & "$src\.venv\Scripts\python.exe" -m pip install -r "$src\requirements.txt"

   `git rev-parse HEAD` must print the commit (a) printed. The folder is made fresh (one that is there
   already may be another account's, made to be found: remove it, as administrator, and start again),
   then locked at once: SYSTEM's and the Administrators' alone (owned by the Administrators, inheriting
   nothing from ProgramData, where every user may make folders), before the clone fills it; git
   (installed for all users) runs with no system or global configuration and no hooks, so nothing of
   any account's git configuration runs. Anything another account slipped in before the lock (it would
   be that account's) stops the scripts later. Your daily account never writes this copy;
   `register-prepare` and the host side keep running from your checkout.

   **(c) The build, from the copy**, in the same window:

       powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$src\action_agent\vm\build.ps1" -User <daily account> -DryRun
       powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$src\action_agent\vm\build.ps1" -User <daily account>

   The first prints every change and makes none. The build reads its settings from (a)'s prepared
   registration as `register.ps1` does (every value checked, then shown, with the account that will
   read the VM's folder: the daily account, never the administrator's), hands them to the copy's Python
   as that very text (never your checkout's `settings.yaml`), and asks before it builds (`-Yes` does
   not ask). It makes the VM's folder on a fixed local disk (for SYSTEM and the Administrators; the
   daily account may only read it, `agent.key` among it; an external USB disk can report itself as
   fixed and pass that check: a VM's folder on one is at your own risk, since whoever takes the disk
   away can change what the VM boots), the Ark's own internal switch and subnet
   (marked as this setup's), downloads and checks the ISO, builds the VM unattended (marked, with a
   new door-to-agent key, the Guest Service Interface and Key-Value Pair Exchange off) and sets the
   port and firewall rules. It stops if a VM or switch of the settings' name is there without the
   Ark's marker. The install then takes 15 to 30 minutes (`vmconnect.exe localhost pda-action-agent`
   to watch).

   **On each update** (you pulled a new commit and ran (a) again), before running anything elevated
   again, in an elevated window opened as in (b) (signed in as the administrator), first the copy's
   folder itself (owned by SYSTEM or the Administrators, and no other account may change it: the check
   the scripts run), then the update:

       $src = Join-Path ([Environment]::GetFolderPath('CommonApplicationData')) 'pda-action-agent-source'
       $acl = Get-Acl -LiteralPath $src
       $others = @($acl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier]) | Where-Object { "$($_.AccessControlType)" -eq 'Allow' -and $_.IdentityReference.Value -notin 'S-1-5-18', 'S-1-5-32-544' -and ([int64]$_.FileSystemRights -band 0x500D0156) })
       if ($acl.GetOwner([Security.Principal.SecurityIdentifier]).Value -notin 'S-1-5-18', 'S-1-5-32-544' -or $others.Count) { throw "$src may be changed by another account: remove it and make the copy again as in (b)" }
       $env:GIT_CONFIG_NOSYSTEM = '1'; $env:GIT_CONFIG_GLOBAL = 'NUL'
       $git = Join-Path ([Environment]::GetFolderPath('ProgramFiles')) 'Git\cmd\git.exe'
       & $git -C $src -c core.hooksPath=NUL fetch origin
       & $git -C $src -c core.hooksPath=NUL checkout --detach <commit>
       & $git -C $src rev-parse HEAD
       & "$src\.venv\Scripts\python.exe" -m pip install -r "$src\requirements.txt"

   (`rev-parse` must print the commit (a) printed; `pip` again only when `requirements.txt` changed.)
   **An account that is an administrator behind UAC**: for such an account the copy is good hygiene,
   not a boundary: a program running as it can ask for elevation anyway (Microsoft does not treat UAC
   as a security boundary; T5, DR-64). Where you can, use a standard account for every day and an
   administrator's for these steps.
6. **Run the network check** (the ordinary window, the host side still running):
   `.venv\Scripts\python -m action_agent netcheck`. **It must find nothing but the proxy**: it ends
   `passed: only the proxy answered`. If it says something else was reached, stop the VM and tell the
   next session what it printed.
7. **A look at Hyper-V sockets** (read-only, optional): in Windows PowerShell,
   `Get-ChildItem 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Virtualization\GuestCommunicationServices' | Select-Object PSChildName, @{n='Name';e={$_.GetValue('ElementName')}}`
   lists the services a VM could open a Hyper-V socket to (DR-51, T5). The Ark registers none; if one
   you do not know is there, tell the next session its name.

**Before step 2's check** (start, stop and rebuild from the page):

8. **Register the VM's tasks, once** (Part J3, DR-64), after the build, in two steps: the first as
   your daily account (the one the page's host side runs as), the second as administrator, from the
   administrator's copy (step 5). The elevated step runs nothing from your checkout or your
   environment (no git, no Python, no module from your Documents, no profile): it reads what the first
   step prepared, as data.

   **(1) As your daily account, in an ordinary window (not elevated)**, from the repository:

       .venv\Scripts\python -m action_agent register-prepare

   It writes what is to be registered into your own folder
   (`<LocalAppData>\pda-action-agent\registration.json`: the settings as they are now, your account's
   name and SID, your seed staging folder, and the SHA-256 of `vm.ps1`, `common.ps1` and
   `config.json`) and prints them with the checkout's git state: its commit, whether a remote-tracking
   branch (one you pulled) holds it, whether anything in `action_agent\vm` differs from that commit,
   and `git diff --stat`. **Check what it prints**: SYSTEM will run what your checkout holds at this
   moment, and any program running as you can write the checkout, so **register only a change you
   pulled yourself**. If git says the commit is not one you pulled (no remote branch holds it) or
   something is `CHANGED from that commit`, stop and find out why. Keep the window open: you compare its
   SHA-256 in the next step. It refuses to run elevated.

   **(2) As administrator**, in an elevated window opened as in step 5 (b): **signed in as the
   administrator** (Ctrl+Alt+Del, Switch user; never "Run as different user" from your daily account's
   session), or from your own account if it is your only one and an administrator behind UAC
   (hygiene, not a boundary); `-User` names the daily account either way. First bring the
   administrator's copy to the commit step (1) printed (step 5, "On each update": its folder checked
   first; `git rev-parse HEAD` must print that commit), then, from the copy:

       powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$src\action_agent\vm\register.ps1" -User <daily account> -WhatIf    (prints each step, runs none)
       powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$src\action_agent\vm\register.ps1" -User <daily account>

   (`<daily account>` as step (1) printed it, `COMPUTER\name`; `-Prepared <file>` instead reads a file
   written with `register-prepare --out <file>`.) Run elevated from anywhere but an admin-only copy
   (your checkout among them), it stops before it loads anything; it takes its modules from Windows'
   own folders alone. It finds the prepared file in that account's own
   profile (as the registry names it), checks every value in it (the names, the subnet and the
   addresses, the ports, the sizes; `vm_dir` a plain full path outside Windows', the programs' and
   every account's profile folders, on a fixed local disk; the staging folder inside the daily
   account's own profile; nothing unprintable in a path or a name; every derived value exactly as the
   settings give it) and stops on any it would not register, before it shows anything as acceptable.
   Then it shows them all, with the account the tasks are for (its name and SID), the full command
   SYSTEM will run (Windows PowerShell from Windows' own System folder) and the SHA-256 as prepared,
   and it stops if `vm.ps1` or `common.ps1` in the copy differ from what step (1) saw. For each file it
   shows the copy registered now against the new one (lines added and removed; `-ShowDiff` prints the
   scripts' changed lines). **Check that the SHA-256 are the ones step (1) printed, then answer yes**
   (`-Yes` goes on without asking; `-WhatIf` shows all of it and asks nothing). It copies the very bytes
   it showed.

   It copies `vm.ps1` and `common.ps1` into `<ProgramData>\pda-action-agent\<vm_name>\task` on the
   system drive, whatever disk the VM's folder is on (only SYSTEM and the Administrators may change it
   and the folders above it; the daily account may read it), with the prepared settings (`config.json`), and
   registers four tasks in Task Scheduler's `\pda-action-agent\` folder that run that copy as SYSTEM
   with fixed arguments; the daily account (the prepared SID, not the elevated window's) may run them
   (the page's controller does, by name) but not change them or hand them anything. It ends
   `registered: ...`. If you later change the settings or update the repository's VM scripts, the page
   says "register again" and which file changed (the VM's script, its shared functions, or the
   settings): do both steps again (the tasks keep running the copy an administrator put there until
   then; before step (2), bring the administrator's copy to the new commit). In Task Scheduler (taskschd.msc) you can see the four tasks under `pda-action-agent`, each
   "Run as SYSTEM"; `last-<action>.json` in the task folder holds each one's last result. What only
   this run proves (no test could, without an administrator): Task Scheduler takes the tasks and their
   security descriptor (the script reads each back and unregisters all four if any differs), the
   folder's owner and permissions take, the daily account may run the tasks (the page's Start works),
   and a rebuild by SYSTEM (step 9). To take them away, in an elevated window opened as above:
   `powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$srcction_agentm
egister.ps1" -User <daily account> -Remove`
   (the administrator's copy): it unregisters the tasks of the VM the prepared settings name and removes their
   copy; tasks this setup made for another VM name (another Ark setup, or settings you changed since)
   are listed and left, unless you add `-All`, which asks again.
   **If you used the fallback below before** (the daily account is in "Hyper-V Administrators"): once
   the tasks are registered the page needs it no more, and every program that account runs keeps its
   power while it stays in. Take it out, in the same elevated window, naming the daily account, then
   sign that account out and in: `Remove-LocalGroupMember -SID S-1-5-32-578 -Member <daily account>`.
   `register.ps1` warns while the daily account is still in the group; it never changes the group
   itself.
   **An account that is an administrator**: the tasks keep the page's actions from needing standing
   administrator rights, which is the whole gain for a standard account. If your daily account is an
   administrator behind UAC prompts, a program running as you can already ask for elevation (Microsoft
   does not treat UAC as a security boundary), so the gain there is narrower; where you can, use a
   standard account for every day and an administrator's only for steps like this one (T5, DR-64).
   **The fallback, without tasks** (not recommended): adding yourself to the "Hyper-V Administrators"
   group (`Add-LocalGroupMember -SID S-1-5-32-578 -Member <daily account>` in an elevated window
   opened as step 5 (b) says, then sign out and in) lets the controller run `vm.ps1` as you for state, start and stop. **The trade-off**:
   membership of that group is effectively administrator on this machine (a member controls every VM
   and can attach any disk to one), and every program you run gains it, not the controller alone (T5,
   P7). Even then the page's Rebuild does not work (the VM's folder is locked: only SYSTEM and the
   Administrators may write it, DR-51); rebuild by hand in an elevated window, from the administrator's
   copy (step 9's command).
9. **Run the rebuild from the page.** This needs the page through its **tailnet sidecar** (the
   compose file `deploy/compose.page-tailnet.yaml` and your Tailscale auth key: deploy/README.md): the
   development override on 127.0.0.1 refuses the VM link (the controller will not link to a page
   started in development mode, DR-55), so the action agent's section stays "not linked" there. With
   the Ark up through the sidecar, the host side running (restart it after step 8: it says
   `controller: ... through its SYSTEM tasks`) and the tasks registered, open **Domains** on your
   phone: the action agent's section shows the VM's state and the tasks' last run. Rebuild...,
   Rebuild now: the controller stages a new seed in your staging folder, the rebuild task checks it
   (refused: "the task refused the new seed") and rebuilds; after 15 to 30 minutes the page says
   "Rebuilt: a clean VM, and only its proxy answers it" (the new VM answered the door and its network
   check passed). **Without the sidecar**, the same proof by hand: in an elevated window opened as
   step 5 (b) says (signed in as the administrator),
   `powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$src\action_agent\vm\vm.ps1" -Action Rebuild -User <daily account>`
   from the administrator's copy (step 5; it takes the prepared settings, as the build does) (or run the
   task: `schtasks /Run /TN "\pda-action-agent\pda-action-agent-rebuild"` from an ordinary window,
   after `.venv\Scripts\python -m action_agent stage-seed` staged a seed), wait for the install, then
   `.venv\Scripts\python -m action_agent netcheck` in the ordinary window (it must end `passed: only
   the proxy answered`).

**Before step 3**: your choice of where the stranger's build runs on a clean setup (a Windows
evaluation VM with nested virtualisation, or a clean Windows account on this machine); step 3 is
parked until then.

To take it all away, in an elevated window opened as step 5 (b) says (signed in as the administrator,
without a profile), from the administrator's copy (`$src` as step 5 sets it): first the tasks and their
copy, then the VM (it keeps the ISO; it removes only a VM and a switch carrying this setup's marker,
and deletes files only inside the VM's folder, following no link, and of the VM's own folder only what
Hyper-V made: anything else there stops it, saying what, DR-51):

    powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$srcction_agentm
egister.ps1" -User <daily account> -Remove
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$srcction_agentmuild.ps1" -User <daily account> -Remove

and, in the same window, take the daily account out of "Hyper-V Administrators" if you added it:
`Remove-LocalGroupMember -SID S-1-5-32-578 -Member <daily account>`.

## Tests

`action_agent/tests/`: the settings and the wall's rules as data (`test_config.py`); the seed against
a golden file (`test_seed.py`); the boot copy on a made-up ISO 9660 image (`test_bootiso.py`); the
network check's judge on recorded outcomes (`test_netcheck.py`); the proxy (`test_proxy.py`) and the
door with the agent's listener (`test_door.py`) in process on loopback; the controller with a made-up
runner (`test_controller.py`); the tasks' controller side, the staged seed's check and the "register
again" comparison with `schtasks` and the ISO maker replaced (`test_tasks.py`); register.ps1 and the
tasks' side of vm.ps1 by their syntax tree, a `-WhatIf` under the guard, Task Scheduler's cmdlets
replaced by recording functions, and the task folder's and staged seed's checks on made-up folders
(`test_register.py`); the prepared registration's checks, value by value, and a whole run made to look
elevated for another daily account with a git.exe and a python.exe planted first on PATH and a git
filter driver in a made-up checkout, none of which may run (`test_register_prepared.py`); the
administrator's copy's check on access lists and made-up copies (a copy this account may write refused
before its planted code runs), modules planted first on the module path never imported, the VM's
folder on a fixed volume, the folders and key for the daily account, an older copy's run lock replaced,
and (J3's fourth review) a planted file or folder in the copy's root or its packages refused, the
elevated Python's bootstrap not running a planted `argparse.py`, folders and the key made with their
permissions, the folders above the Python asked, Hyper-V's per-VM accounts on the VM's folders alone,
no test's PowerShell naming this machine's ProgramData (`test_admin_copy.py`); the PowerShell scripts' parameters, the wrapping of every Hyper-V,
network and firewall command, and their dry runs under guards that stop the run if any such command
were called (`test_scripts.py`, `guard.ps1`; skipped without Windows PowerShell). The page's side is in
`web/tests/test_vm_api.py` and `web/app/tests/vm.test.js`. No test starts Hyper-V or a VM.
