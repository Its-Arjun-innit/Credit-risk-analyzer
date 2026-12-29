# Put the demo on AWS, step by step

**The live demo does not use AWS.** It runs on [free hosting](deploy-free.md). This guide is an alternative that nobody has tried yet.

This guide puts the API and the demo page on one small server from Amazon Lightsail. You need no AWS experience. The database is not used.

**It costs money.** The server is about $12 a month before tax, billed by the hour. **Stopping it does not stop the bill. Only deleting it does.** Step 10 shows how.

AWS prices and buttons change. Prices were checked on 29 December 2026, and the links are at the end. The steps come from AWS, GitHub and Docker documentation and from the files in this repo. Expect small differences.

## Before you start

You need:

- An AWS account with a payment card, and two-step sign-in (MFA) switched on
- Admin access to the GitHub repo, which is private
- The latest version of the project pushed to the `main` branch on GitHub. The server can only fetch what is on GitHub.

**New to AWS?** A new account can get $100 in credits, and up to $100 more for completing activities. On the Free plan you are not charged, but AWS closes the account after 6 months or when the credits run out, whichever comes first. The Paid plan charges your card once the credits are gone. If you have had an AWS account before, you do not get these credits.

## 1. Set a billing alert

Do this first.

1. Open the [Billing and Cost Management console](https://console.aws.amazon.com/cost-management/).
2. Choose **Budgets** on the left, then **Create budget**.
3. Choose **Use a template (simplified)**, then **Monthly cost budget**.
4. Enter an amount, such as `15`, and your email address.
5. Choose **Create budget**.

An alert is only an email. It does not stop the server or the bill. AWS updates budgets about every 8 to 12 hours, so an alert can arrive late. If credits are paying, check how much credit is left on the **Credits** page of the same console.

## 2. Create the server

1. Open the [Lightsail console](https://lightsail.aws.amazon.com/) and choose **Create instance**.
2. Choose the Region nearest to you. Write it down, because you will need it when you delete everything.
3. Platform: **Linux/Unix**.
4. Choose **OS Only** (it may be called **Operating System (OS) only**), then **Ubuntu 24** (24.04 LTS).
5. Leave automatic snapshots off. They cost extra, and everything here can be rebuilt from GitHub.
6. Network type: **Dual-stack**.
7. Size: the **$12 a month** plan with **2 GB of memory**, 2 vCPUs and a 60 GB disk.
8. Name it `credit-risk`, then choose **Create instance**.
9. Wait until it says **Running**.

**Why 2 GB?** On a Windows PC the API used about 300 MB and the page about 70 MB, with one visitor. Ubuntu, Docker and the build need room as well. The $7 plan has 1 GB, which leaves little to spare. The use inside the containers has not been measured. Step 6 shows how to check it.

## 3. Set the firewall

A new server accepts SSH (port 22) and web traffic (port 80) from anyone. Change that.

1. Find your own address: open https://checkip.amazonaws.com.
2. In Lightsail, choose your server, then the **Networking** tab.
3. Under **IPv4 Firewall**, make the rules match this table. The pencil icon edits a rule.

   | Application | Port | Who can connect |
   |---|---|---|
   | SSH | 22 | Tick **Restrict to IP address** and enter your address. Also tick **Allow Lightsail browser SSH/RDP**. |
   | Custom, TCP | 8501 | Any address. This is the demo page. |

4. Delete the **HTTP** rule for port 80. Nothing uses it.
5. Under **IPv6 Firewall**, delete every rule. IPv6 has its own list, and its SSH rule is open to everyone too.

**Do not open port 8000.** The API answers only to the server itself, and the page reaches it there.

If your home address changes, the browser terminal in step 4 still works. Edit the SSH rule only if you use your own SSH program.

## 4. Install Docker

1. On your server's page, open the **Connect** tab and choose **Connect using SSH**. A terminal opens in your browser.
2. Install the updates and Git:

   ```bash
   sudo apt update && sudo apt upgrade -y
   sudo apt install -y ca-certificates curl git
   ```

   If a screen asks about a changed settings file or a restart of services, keep the default answer.

3. Add Docker's own package source. Paste the whole block:

   ```bash
   sudo install -m 0755 -d /etc/apt/keyrings
   sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
   sudo chmod a+r /etc/apt/keyrings/docker.asc
   echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" | sudo tee /etc/apt/sources.list.d/docker.list
   ```

4. Install Docker and check it:

   ```bash
   sudo apt update
   sudo apt install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
   sudo docker run --rm hello-world
   ```

   You should see "Hello from Docker!".

5. Restart the server so the updates take effect: `sudo reboot`. Wait a minute, then connect again.

## 5. Let the server read the private repo

A deploy key opens one repo only, and here it can only read. Never put your GitHub password, a personal token or your own SSH key on the server.

1. On the server, make a key:

   ```bash
   ssh-keygen -t ed25519 -N "" -C "credit-risk-server" -f ~/.ssh/id_ed25519
   cat ~/.ssh/id_ed25519.pub
   ```

2. Copy the line it prints, which starts with `ssh-ed25519`. This is the public half, which is safe to share. Never copy the file without `.pub`.
3. On GitHub, open the repo, then **Settings > Deploy keys > Add deploy key**.
4. Title: `lightsail`. Paste the line into **Key**. Leave **Allow write access** unticked. Choose **Add key**.
5. Back on the server, fetch the code:

   ```bash
   git clone git@github.com:Its-Arjun-innit/Credit-risk-analyzer.git ~/credit-risk
   cd ~/credit-risk
   ```

6. The first time, SSH shows GitHub's fingerprint. Check that it is `SHA256:+DiY3wvvV6TuJJhbpZisF/zLDA0zPMSvHdkr4UvCOqU`, then type `yes`. GitHub [lists it here](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/githubs-ssh-key-fingerprints).

The demo needs no `.env` file and no password. Do not copy yours to the server.

## 6. Start it

```bash
cd ~/credit-risk
sudo docker compose up -d --build --wait api app
```

Keep `api app` at the end. Without it, Docker also tries to start the database, which fails without a password.

The first build downloads Python and the packages, so it takes several minutes. The command returns when both parts are healthy.

Check it on the server:

```bash
sudo docker compose ps
curl http://localhost:8000/health
free -h
sudo docker stats --no-stream
```

- `ps` should list `api` and `app`, both **healthy**, and no `db`.
- `curl` should print `"status":"ok"` and a model version.
- `free` shows the memory left, under **available**. `stats` shows what each part uses.

## 7. Open it

Your server's public IPv4 address is at the top of its Lightsail page. In these addresses, replace `YOUR-SERVER-IP` with it.

1. Open `http://YOUR-SERVER-IP:8501`. Press **Tight budget**. A decision should appear.
2. Open `http://YOUR-SERVER-IP:8000/health`. This should **fail**, because only the page is public.
3. Try the page on your phone with Wi-Fi off, to check that others can reach it.

**The page uses plain HTTP, not HTTPS.** The browser will say "Not secure". Someone on the network between a visitor and the server could read or change what is sent. The page also has no login, so anyone with the address can use it. Enter invented applicants only, and tell visitors the same. HTTPS would need a domain name and one more service, which this project does not include.

**Keep the same address (optional).** The address changes if you stop and start the server. A `sudo reboot` is not a stop. To keep one address, choose **Networking > Create static IP** in the left menu and attach it to the server. It is free while attached. It costs $0.005 an hour once it has been unattached for more than an hour, so delete it in step 10.

## 8. If something is wrong

| Problem | Try |
|---|---|
| The page does not load | Use `http`, not `https`, and add `:8501`. Check the firewall rule. Then run `sudo docker compose ps`. |
| The page says the scoring service can't be reached | `sudo docker compose logs api` |
| The page is still down a few minutes after a reboot | The parts should restart by themselves. If not, run `cd ~/credit-risk && sudo docker compose up -d --wait api app` |
| `Permission denied (publickey)` from Git | Repeat step 5. The key on GitHub must match `cat ~/.ssh/id_ed25519.pub`. |
| The build stops with `Killed` | The server ran out of memory. Check that you chose the 2 GB plan. |

## 9. Update it

Push your changes to GitHub first. Then, on the server:

```bash
cd ~/credit-risk
git pull
sudo docker compose up -d --build --wait api app
sudo docker image prune -f
```

The page is offline for a short time. The last line deletes old images that nothing uses.

Install security updates now and then:

```bash
sudo apt update && sudo apt upgrade -y
sudo reboot
```

The page comes back by itself after a few minutes.

To take the page offline for a while, run `sudo docker compose down`. **You still pay for the server.**

## 10. Delete everything

Do this when you no longer need the demo. It cannot be undone, but steps 2 to 6 rebuild it.

In the [Lightsail console](https://lightsail.aws.amazon.com/):

1. **Server:** on **Instances**, open the **⋮** menu next to `credit-risk`, choose **Delete** and confirm. This also deletes its automatic snapshots.
2. **Static IP:** choose **Networking**. If a static IP is listed, open its **⋮** menu and choose **Delete**. It is not deleted with the server.
3. **Snapshots:** choose **Snapshots**. Delete any that are listed. Snapshots you made yourself stay after the server is gone and cost $0.05 per GB a month.
4. **Everything else:** check **Storage**, **Databases** and any other section. This guide creates nothing there, so they should be empty.
5. **Other Regions:** if you ever tried another Region, look for servers, static IPs and snapshots there too.

Then:

6. **GitHub:** open the repo's **Settings > Deploy keys** and delete `lightsail`.
7. **Check the bill:** look at **Bills** in the [Billing console](https://console.aws.amazon.com/billing/home) after two days, and again at the start of next month. You pay for the hours the server existed. Nothing new should be added.
8. Keep the budget from step 1. It will warn you if you missed something.

## What it costs

| Item | Price before tax |
|---|---|
| Server, 2 GB, with a public IPv4 address | $12 a month at most, charged by the hour until deleted |
| The same server, stopped | The same price |
| Static IP, attached | Free |
| Static IP, unattached for over an hour | $0.005 an hour |
| Snapshots | $0.05 per GB a month |

The plan includes 3 TB of data transfer a month. Some Regions, such as Mumbai and Sydney, include half of that. This demo needs very little.

## Sources

- [Lightsail pricing](https://aws.amazon.com/lightsail/pricing/)
- [Lightsail billing questions](https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-frequently-asked-questions-faq-billing-and-account-management.html): stopped servers, static IPs, snapshots, free credits
- [AWS Free Tier questions](https://aws.amazon.com/free/free-tier-faqs/)
- [Create a budget from a template](https://docs.aws.amazon.com/cost-management/latest/userguide/budget-templates.html) and [how often budgets update](https://docs.aws.amazon.com/cost-management/latest/userguide/budgets-managing-costs.html)
- [Create a Lightsail server](https://docs.aws.amazon.com/lightsail/latest/userguide/getting-started-with-amazon-lightsail.html)
- [Lightsail firewalls](https://docs.aws.amazon.com/lightsail/latest/userguide/understanding-firewall-and-port-mappings-in-amazon-lightsail.html) and [how to edit the rules](https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-editing-firewall-rules.html)
- [Delete a server](https://docs.aws.amazon.com/lightsail/latest/userguide/delete-an-amazon-lightsail-instance.html), [a static IP](https://docs.aws.amazon.com/lightsail/latest/userguide/how-to-delete-static-ip.html), [snapshots](https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-deleting-snapshots.html)
- [Install Docker on Ubuntu](https://docs.docker.com/engine/install/ubuntu/)
- [GitHub deploy keys](https://docs.github.com/en/authentication/connecting-to-github-with-ssh/managing-deploy-keys)
