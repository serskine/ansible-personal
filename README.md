# Personal Ansible

This project will manage a mixed fleet of macOS, Windows, and Linux machines.
The bootstrap, server, and arcade roles are placeholders. An optional website
role can be enabled explicitly on the Linux server.

## Inventory

| Host | Operating system | Purpose |
| --- | --- | --- |
| `daughter` | macOS | General machine |
| `envy` | Windows 11 | Laptop |
| `server` | Linux Mint Cinnamon | Server |
| `pacman-arcade` | Windows 10 | Arcade |
| `sf2-arcade` | Windows 10 | Arcade |

`inventory/hosts.yml` groups hosts by operating system and by purpose. The host
names are inventory aliases; configure actual addresses and connection details
before adding or running tasks that connect to machines. Windows targets need
an explicitly configured supported transport, such as WinRM or SSH, and may
require additional controller dependencies. Keep passwords and other secrets
out of the inventory; use Ansible Vault or another secure credential source.

## Layout

- `site.yml`: runs bootstrap for all hosts, server tasks for `servers`, and
  arcade tasks for `arcade`.
- `roles/bootstrap`: future common and operating-system-specific setup.
- `roles/server`: future server software and storage configuration.
- `roles/arcade`: future arcade software and ROM deployment.
- `roles/website`: opt-in welcome page and contact form for the server.

## Bootstrap Linux Mint

Copy a checkout of this project to the Mint server, open a terminal in the
checkout, and run:

```shell
sudo bash scripts/bootstrap-mint.sh
```

The script installs the distribution's `ansible`, `openssh-client`, `rsync`,
and `sudo` packages if needed, copies the project into `/opt/ansible-personal`,
and creates the `ansible` user if it does not already exist. For a new account, enter and
confirm its password when prompted; the password is not stored in the project.
An existing account's password is left unchanged. The account is added to the
`sudo` group, which normally requires the user's password for sudo on Mint;
existing local sudoers rules can change that behavior. The installed project is
owned by root and readable by the `ansible` user's primary group. Do not put
unencrypted secrets in the copied project files.

The bootstrap also creates an Ed25519 SSH key pair for the `ansible` account
at `~ansible/.ssh/ansible-personal`, prompting for a passphrase. Use a nonempty
passphrase; if you leave it empty, the script stops and shows how to set one.
Existing key pairs are preserved, and an incomplete pair must be resolved
manually. The script prints the public key (`ansible-personal.pub`) for
installation on the other machines. Never share the private key or its
passphrase. This key is for connections **from the Mint server**; it does not
give another PC access to the server.

The script can be rerun to update the installed copy. It does not remove files
that were deleted from the checkout, and it does not run the playbook or set up
remote access. Review the installed copy before running it, especially after
removing or renaming tasks. The checkout must include the paths listed in the
script; Git metadata and unrelated files are not copied.

To run Ansible as the new user, sign in as `ansible` or use
`sudo -iu ansible`, then change to `/opt/ansible-personal`. For tasks that need
administrator privileges, configure privilege escalation in the playbook and
use `ansible-playbook --ask-become-pass`; enter the account's password when
prompted. The optional website role requires privilege escalation.

After installing the public key on the target machines and configuring their
connection details, load the private key into an SSH agent and tell Ansible
which key to use:

```shell
eval "$(ssh-agent -s)"
ssh-add ~/.ssh/ansible-personal
ansible-playbook --private-key ~/.ssh/ansible-personal site.yml
```

`ssh-add` prompts for the key's passphrase. The key is not installed on
targets by the bootstrap, and their SSH services are not configured yet.

Run Ansible from a supported control node, such as Linux, macOS, or WSL. With
Ansible installed, inspect the inventory and check the playbook syntax with:

```shell
ansible-inventory --graph
ansible-playbook --syntax-check site.yml
```

Once connection details and tasks are in place, run `ansible-playbook site.yml`.
All future tasks should be idempotent: a repeat run against an already
configured machine should report no changes. Prefer declarative Ansible modules
and explicitly guard any commands that cannot otherwise be made idempotent.

## Optional website

The website role serves a welcome page and a contact form on the Mint server.
It is **disabled by default** and does not change DNS or install Cloudflare
Tunnel. The application listens only on `127.0.0.1:8080`; it is not publicly
accessible until a tunnel is configured. The form sends to the private
recipient via an authenticated SMTP relay using STARTTLS, and requires
Cloudflare Turnstile verification. It does not host mailboxes or receive mail.

Before enabling it:

1. Choose an SMTP relay that supports authenticated STARTTLS and authorize a
   sender address on your domain. Configure the relay's required SPF, DKIM,
   and other DNS records in Cloudflare; follow its DMARC guidance as well.
   Send-only mail does not require setting an MX record. The recipient address
   can be your existing Gmail address. Keep relay credentials private.
2. Create a Cloudflare Turnstile widget for `www.mepcoinvestments.ca` and
   obtain its site key and secret key. The server verifies each token and its
   hostname before attempting delivery.
3. As the `ansible` user on the Mint server, create an encrypted variables
   file outside the project using `ansible-vault create ~/website-vault.yml`.
   Enter the following YAML, replacing every placeholder:

   ```yaml
   website_enabled: true
   website_recipient: "YOUR_PRIVATE_RECIPIENT_ADDRESS"
   website_sender: "YOUR_AUTHORIZED_SENDER_ADDRESS"
   website_smtp_host: "YOUR_SMTP_RELAY_HOST"
   website_smtp_port: 587
   website_smtp_username: "YOUR_SMTP_USERNAME"
   website_smtp_password: "YOUR_SMTP_PASSWORD"
   website_turnstile_site_key: "YOUR_TURNSTILE_SITE_KEY"
   website_turnstile_secret: "YOUR_TURNSTILE_SECRET"
   ```

4. From `/opt/ansible-personal`, run the server play locally:

   ```shell
   ansible-playbook site.yml --limit server -e ansible_connection=local \
     -e "@$HOME/website-vault.yml" --ask-vault-pass --ask-become-pass
   ```

   This installs Python and Gunicorn and starts a dedicated systemd service.
   The decrypted application configuration is stored on the server at
   `/opt/personal-website/config.json`, readable only by root and the service
   account's group. Protect the server and its backups accordingly. Do not put
   the unencrypted values in this repository or share the vault password.

5. In Cloudflare Zero Trust, create a **remotely managed Cloudflare Tunnel**,
   install its connector on the Mint server using Cloudflare's instructions,
   and add a published application route for `www.mepcoinvestments.ca` to
   `http://127.0.0.1:8080`. Cloudflare creates the corresponding DNS record.
   Resolve any conflicting existing `www` record first. Treat the tunnel token
   as a secret; do not commit it. The tunnel makes an outbound connection, so
   do not forward web, SSH, or desktop ports from the router.

Visit `https://www.mepcoinvestments.ca/` and submit a test message after the
relay and tunnel are configured. The form reports a failure if verification
or delivery fails; inspect `journalctl -u personal-website` on the server.
Turnstile reduces automated abuse but is not a delivery or spam guarantee;
configure Cloudflare rate limiting as appropriate. The recipient is not
included in the page or form response, though the relay and mail system can
see it. The apex domain and other services are not configured by this role.

## Planned remote access

Remote access is not configured yet. The intended setup is:

- Tailscale on each machine and the connecting PC, with SSH and desktop access
  over the tailnet rather than ports forwarded directly to the internet.
- SSH on every machine, using public keys. Existing password authentication
  settings will remain unchanged until key access has been verified.
- macOS Screen Sharing for `daughter`, accessed with a VNC viewer, not RDP.
- Remote access to the existing Linux Mint desktop on `server`; the RDP
  implementation and its security settings still need to be established.
- Built-in RDP on Windows editions that support hosting it; RustDesk is the
  intended alternative for Windows Home, using a RustDesk client.

Tailscale requires enrollment and tailnet access rules. Desktop and SSH services
also need host firewall rules appropriate to the existing configuration; simply
installing Tailscale does not restrict services to the tailnet. Do not forward
SSH, RDP, VNC, or RustDesk ports to the public internet. Machine-specific user
accounts, SSH public keys, Windows editions, and desktop authentication details
are still needed before the access setup can be implemented safely.

### Create an SSH key on a Windows client

In PowerShell on the computer you will connect from, run:

```powershell
if (-not (Test-Path "$env:USERPROFILE\.ssh")) {
    New-Item -ItemType Directory -Path "$env:USERPROFILE\.ssh"
}
ssh-keygen -t ed25519 -f "$env:USERPROFILE\.ssh\ansible-personal"
```

Choose a strong passphrase when prompted. If the file already exists, do not
overwrite it unless you intend to replace that key. Display the public key with:

```powershell
Get-Content "$env:USERPROFILE\.ssh\ansible-personal.pub"
```

The `.pub` file can be shared for installation on the target machines. Keep
the private key (`ansible-personal`, without `.pub`) and its passphrase private.
This project does not yet install the key or configure access on any host.

## Planned work

The arcade machines are intended to run LaunchBox and receive ROMs from the
server. The server is intended to provide Plex, Minecraft, Nexus, and remote
file storage. Installation methods, versions, credentials, storage paths,
network access, and the intended Nexus product still need to be specified
before implementing these services.
