# The action agent

The part that acts in the world (fills a form, books a slot), in its own virtual machine, opening no route to the data store or the gateway (the gateway's side reaches it through a door on the host side), acting only after the user approves a card that shows exactly what it will do. Its gate and its VM build live here.

**Status:** stage J built (the VM, its wall, its proxy, the host-side door, the network check, and start, stop and rebuild from the page); stage K (the gate: an approval card for every action, reports worded by code) to come ([roadmap](../docs/roadmap.md)). Building and starting the VM needs you once, as administrator: [your checklist](#your-checklist) below. The decisions are DR-50 to DR-55 in [decisions.md](../docs/decisions.md).

## What is here

```
 the page (Domains) --/api/vm--> page's server  <==docker exec: python -m web vm-link==  controller --vm.ps1--> Hyper-V
                                                                                           |
 this machine:  python -m action_agent host  =  proxy (switch address, proxy_port) + door (127.0.0.1, door_port) + controller
                                                  ^                                  |
                                                  | the VM's one way out             | this machine's one way in
                                                  |                                  v
 the VM (internal switch, no NAT, port ACLs):  apt, later the agent's browser    agent's listener (agent_port)
```

| File | What it is |
|---|---|
| `vm/build.ps1` | builds the VM, once, as administrator (DR-50): folder (its own ACL: SYSTEM and the Administrators change it, you only read it, DR-51), ISO (checked; the unattended copy's SHA-256 kept), switch (marked as this setup's), firewall, this machine's address on the switch, the VM with its seed, its marker, two integration services off and its port ACLs; `-DryRun` prints every change and makes none; `-Remove` takes away what carries this setup's marker |
| `vm/vm.ps1` | `-Action State\|Start\|Stop\|Rebuild` for the settings' VM alone, and only while it carries this setup's marker, as a member of "Hyper-V Administrators" (no admin prompt for state, start and stop; a rebuild writes into the VM's folder, which you may only read, so it runs elevated); the controller runs it |
| `vm/common.ps1` | what both share: every change through `Invoke-Change`, every read through `Read-State` (a dry run runs and reads nothing) |
| `vm/user-data.tmpl` | the unattended install: a static address, no gateway, no DNS, the proxy for the installer and apt, one locked system account, no SSH server |
| `vm/netcheck.py` | the network check, inside the VM (DR-54): passes when only the proxy answers |
| `vm/vm_agent.py` | the agent's listener inside the VM: where the host-side door hands it work (stage J: `hello`, `netcheck`), for a request carrying the door's key alone |
| `config.py` | the settings as the scripts read them (`python -m action_agent vm-config`), and the wall's rules as data (DR-51) |
| `seed.py`, `bootiso.py` | the seed's user-data (with a new door-to-agent key each time, also kept in the VM's folder as `agent.key`), and the copy of the Ubuntu ISO that installs with nobody at the keyboard |
| `proxy.py` | the VM's one way out: the public web on 80 and 443, names looked up here, every address vetted (DR-52) |
| `door.py` | the host-side door: 127.0.0.1 alone, a token made at each start in `secrets/door.token`; it sends the VM's folder's key with every request to the agent (DR-53) |
| `controller.py` | start, stop and rebuild from the page, with fixed command lines, for the settings' VM alone (DR-55) |

```
python -m action_agent vm-config            # the settings, the port ACLs and the firewall rules, as JSON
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
3. **Hyper-V on**, if it is not: in Windows PowerShell as administrator,
   `Enable-WindowsOptionalFeature -Online -FeatureName Microsoft-Hyper-V -All`, then restart.
4. **Start the host side** (an ordinary PowerShell window, in the repository's folder, left open):
   `.venv\Scripts\python -m action_agent host`. It waits for the switch's address, then serves the
   proxy (the installer reaches the web only through it), the door and the page's controller.
5. **Run the build script once in PowerShell as administrator**: Start, type "Windows PowerShell",
   right-click, Run as administrator; then in the repository's folder:
   `powershell.exe -ExecutionPolicy Bypass -File action_agent\vm\build.ps1`
   (add `-DryRun` first to see every change it would make). It makes the VM's folder (for SYSTEM, the
   Administrators and you alone), the Ark's own internal switch and subnet (marked as this setup's),
   downloads and checks the ISO, builds the VM unattended (marked, with a new door-to-agent key, the
   Guest Service Interface and Key-Value Pair Exchange off) and sets the port and firewall rules. It
   stops if a VM or switch of the settings' name is there without the Ark's marker. The install then
   takes 15 to 30 minutes (`vmconnect.exe localhost pda-action-agent` to watch).
6. **Run the network check** (the ordinary window, the host side still running):
   `.venv\Scripts\python -m action_agent netcheck`. **It must find nothing but the proxy**: it ends
   `passed: only the proxy answered`. If it says something else was reached, stop the VM and tell the
   next session what it printed.
7. **A look at Hyper-V sockets** (read-only, optional): in Windows PowerShell,
   `Get-ChildItem 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Virtualization\GuestCommunicationServices' | Select-Object PSChildName, @{n='Name';e={$_.GetValue('ElementName')}}`
   lists the services a VM could open a Hyper-V socket to (DR-51, T5). The Ark registers none; if one
   you do not know is there, tell the next session its name.

**Before step 2's check** (start, stop and rebuild from the page):

8. **Letting the page's controller manage the VM.** A later part (J3) replaces this step with one
   elevated `register.ps1`: narrow scheduled tasks, one per action, running an administrator-only copy
   of the VM script as SYSTEM with fixed arguments, which you may run but not change. Until then, the
   **fallback**: one elevated command adds you to the "Hyper-V Administrators" group, so the
   controller manages the Ark's VM without an admin prompt: in Windows PowerShell as administrator,
   `Add-LocalGroupMember -SID S-1-5-32-578 -Member $env:USERNAME` (the group's fixed SID, whatever the
   language), then **sign out and in**. **The trade-off**: membership of that group is effectively
   administrator on this machine (a member controls every VM and can attach any disk to one), and
   every program you run gains it, not the controller alone (T5, P7). Without it (or J3's tasks) the
   page's Start, Shut down and Rebuild do not work; `vm.ps1` then runs only in an elevated window.
   **Rebuild needs an elevated window even in the fallback**: the VM's folder is locked so that only
   SYSTEM and the Administrators may change it and you may only read it (no program of yours can
   swap a folder in it for a link while an elevated delete runs, DR-51), and a rebuild writes the
   seed, the key and the disk there. So the page's Rebuild reports a failure until J3's SYSTEM task
   runs it; rebuild by hand in Windows PowerShell opened as administrator (step 9's command).
9. **Run the rebuild from the page.** This needs the page through its **tailnet sidecar** (the
   compose file `deploy/compose.page-tailnet.yaml` and your Tailscale auth key: deploy/README.md): the
   development override on 127.0.0.1 refuses the VM link (the controller will not link to a page
   started in development mode, DR-55), so the action agent's section stays "not linked" there. With
   the Ark up through the sidecar, the host side running and J3's SYSTEM task registered, open
   **Domains** on your phone: the action agent's section shows the VM's state. Rebuild..., Rebuild
   now: after 15 to 30 minutes it says "Rebuilt: a clean VM, and only its proxy answers it" (the new
   VM answered the door and its network check passed). **Until then** (no sidecar, or the
   "Hyper-V Administrators" fallback, where the page's rebuild cannot write the VM's folder), the
   same proof by hand: in an elevated
   window, `powershell.exe -ExecutionPolicy Bypass -File action_agent\vm\vm.ps1 -Action Rebuild`, wait
   for the install, then `.venv\Scripts\python -m action_agent netcheck` in the ordinary window (it
   must end `passed: only the proxy answered`).

**Before step 3**: your choice of where the stranger's build runs on a clean setup (a Windows
evaluation VM with nested virtualisation, or a clean Windows account on this machine); step 3 is
parked until then.

To take it all away: `build.ps1 -Remove` as administrator (keeps the ISO; it removes only a VM and a
switch carrying this setup's marker, and deletes files only inside the VM's folder, following no
link, and of the VM's own folder only what Hyper-V made: anything else there stops it, saying
what, DR-51), and remove yourself from "Hyper-V Administrators" if you like:
`Remove-LocalGroupMember -SID S-1-5-32-578 -Member $env:USERNAME`, as administrator.

## Tests

`action_agent/tests/`: the settings and the wall's rules as data (`test_config.py`); the seed against
a golden file (`test_seed.py`); the boot copy on a made-up ISO 9660 image (`test_bootiso.py`); the
network check's judge on recorded outcomes (`test_netcheck.py`); the proxy (`test_proxy.py`) and the
door with the agent's listener (`test_door.py`) in process on loopback; the controller with a made-up
runner (`test_controller.py`); the PowerShell scripts' parameters, the wrapping of every Hyper-V,
network and firewall command, and their dry runs under guards that stop the run if any such command
were called (`test_scripts.py`, `guard.ps1`; skipped without Windows PowerShell). The page's side is in
`web/tests/test_vm_api.py` and `web/app/tests/vm.test.js`. No test starts Hyper-V or a VM.
