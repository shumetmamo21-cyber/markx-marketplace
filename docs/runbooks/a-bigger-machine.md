# A bigger machine

When pages become slow on busy evenings, or before a big day, the site gets a bigger machine (D-199). You do it on your phone. **The site is away for about five to ten minutes;** nothing is lost, and going back to the smaller one is the same way. Choose
a quiet hour, such as four in the morning.

Which one: the table in D-199 (`docs/DECISIONS.md`) says how many people at the same moment each machine carries and what it costs. Prices of Google, Frankfurt, read on 31 December 2026, for a month of 730 hours; the disk, the number and the stores cost what
they cost today:

| Machine | Memory | People at the same moment, about | US dollars a month |
| --- | --- | --- | --- |
| e2-small (today) | 2 GB | 13 | 15.76 |
| e2-medium | 4 GB | 28 | 31.51 |
| e2-standard-2 | 8 GB | 65 | 63.02 |
| e2-standard-4 | 16 GB | 130 (reckoned) | 126.05 |

## Before the first advertisement: how many people can come within one hour?

On an evening on which a shop shows its goods to its customers (measured on 1 January 2027, D-208):

| Machine | People within one hour | The same as |
| --- | --- | --- |
| e2-small (today) | 3,000 | 500 within ten minutes |
| e2-medium | 7,500 | 1,250 within ten minutes |
| e2-standard-2 | 12,000 | 2,000 within ten minutes |

Today's machine was held at 3,000 an hour for eight minutes: 95 of 100 pages were there within 0.33 seconds. **Above that it does not only get slower: at 3,500 an hour the website ran out of its memory, and for about a minute people read that the page does not answer,** until it had started again by itself. On the largest of the three, 16,000 an hour took more than three seconds a page. **Most people open a link in the first ten minutes after it is shown.** So look at the last column: a shop with 5,000 followers of whom one in ten opens it at once (500 people) is what today's machine carries. For two such shops at the same hour, or for a paid advertisement, take the next machine the day before, and go back afterwards if you like.

**UNKNOWN:** how many of a shop's followers really come, and how quickly. The first such evening will show it.

## Before you begin

**The server's number must be yours for good.** Else Google gives it to somebody else in the moment in which the machine is stopped, and the site is at another address. In Cloud Shell do step **6 / 7, the domain** of the visit (`one-visit-to-google-cloud.md`): the first thing that it asks is the number. Say `y`. When it then asks for a name
and you have none yet, type `x`. If the number is yours already, it says so.

## The change (10 minutes)

1. Open **https://shell.cloud.google.com** and sign in.
2. Copy these lines together, with the machine that you want in the first one, paste them, press Enter. They look whether it is one of the four machines above and whether the number is yours, and touch nothing when it is not:

```bash
KIND=e2-medium
S=markx-server; Z=europe-west3-a; export CLOUDSDK_CORE_PROJECT=project-4a51597a-225e-4707-8f3
N=$(gcloud compute instances describe $S --zone=$Z --format='value(networkInterfaces[0].accessConfigs[0].natIP)')
case $KIND in e2-small|e2-medium|e2-standard-2|e2-standard-4) ;; *) KIND= ;; esac
if [ -z "$KIND" ]; then echo "STOP: no such machine in the table / በሰንጠረዡ ውስጥ የሌለ ማሽን"
elif [ -z "$N" ] || ! gcloud compute addresses list --format='value(address)' | grep -qx "$N"; then
  echo "STOP: first make the number yours for good / መጀመሪያ ቁጥሩን የራስዎ ያድርጉት"
else
  gcloud compute instances stop $S --zone=$Z && gcloud compute instances set-machine-type $S --zone=$Z --machine-type=$KIND
  gcloud compute instances start $S --zone=$Z
  case "$(gcloud compute instances describe $S --zone=$Z --format='value(machineType,status)')" in
    *"/$KIND"*RUNNING*) echo "READY: now the launch / አሁን ማስጀመሪያው" ;;
    *RUNNING*) echo "NOT CHANGED: paste the lines again / አልተቀየረም፤ መስመሮቹን እንደገና ይለጥፉ" ;;
    *) echo "THE SERVER STANDS STILL: paste the lines again with KIND=e2-small / ሰርቨሩ ቆሟል፤ መስመሮቹን በ KIND=e2-small እንደገና ይለጥፉ" ;;
  esac
fi
```

3. Wait for **READY** (about two minutes). The site comes back by itself about a minute later, but it still uses only as much as before.
4. **Start the launch as always.** (As always it also brings the newest version, if there is one.) It reads what the machine has and gives each part its share. It says a line "this machine: … MiB of memory, processors: …", and what is different now. The site is away once more for about a minute, while the database and the others start with their new share.
5. Open the site on your phone.

**When it says NOT CHANGED,** look at the site: often it runs on the machine of before. Paste the lines again.

**When it says that Google has no such machine free** (`ZONE_RESOURCE_POOL_EXHAUSTED`): the server is stopped and the site is away. Paste the lines again with `KIND=e2-small`, or with another size.

## Afterwards

- **Settings:** the number of people that the limits allow stays as it is. Nothing has to be changed.
- **A size that you or your architect wrote into `/etc/markx/compose.env` by hand stays,** and the launch names it. Take its line away and start the launch: it is reckoned again. What depends on such a value follows it: a database that is kept small gets small buffers. When a value that the launch wrote shall stay for ever, take it out of the line `MARKX_SIZES_WRITTEN` there.
- **Back to a smaller one:** the same lines with the smaller machine, then the launch. Between the two the parts want more than there is; so do not wait with the launch.

## Who does what

| What | Who |
| --- | --- |
| The number, once | You, step 6 of the visit |
| The lines above, and the launch | You |
| The share of each part | The launch (`infra/production/sizes.sh`) |
| Whether it helped | You: the pages; your architect: `docker stats` on the server |

**Tried:** the launch's reckoning for all four machines, going up, down and up again, with values chosen by hand; the site with several processes on a machine held to each size but the largest. **Never tried:** the lines for the real Google above.
