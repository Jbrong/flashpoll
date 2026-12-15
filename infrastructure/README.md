# Flashpoll infrastructure

Terraform for everything in AWS. One stack (`./`) plus a one-time state bootstrap
(`./bootstrap`).

```
Cloudflare DNS ─▶ CloudFront ─┬─ /*      ─▶ S3 (private, Origin Access Control)
  (ACM cert,            │            + viewer-request function: SPA routing, www → apex
   security headers)    └─ /api/*  ─▶ Lambda function URL
                                       (FastAPI via Mangum, python3.13 arm64)
                                          ─▶ DynamoDB: polls, votes, boards
                                             (provisioned, TTL)
```

| Module | What it creates |
|---|---|
| `modules/dynamodb` | `polls`, `votes` and `boards` tables with TTL, and the polls admin-token GSI |
| `modules/api` | Lambda, least-privilege IAM role, function URL, log group |
| `modules/site` | S3 bucket, CloudFront distribution and function, ACM cert, DNS records, security headers, the 2-second board snapshot cache |

### How requests reach the API safely

- CloudFront adds a secret `X-Origin-Verify` header to every `/api/*` request. The Lambda
  rejects requests without it, so the raw function URL is useless on its own.
- The API reads the voter's IP from `CloudFront-Viewer-Address`, which CloudFront sets and
  viewers can't forge. (`X-Forwarded-For` is ignored.)
- Only `Content-Type`, `X-Voter-Token`, `X-Admin-Token` and `CloudFront-Viewer-Address` are
  forwarded to the API, and the app never logs request headers, so tokens never land in logs.

---

## First deploy (runbook)

### 0. Prerequisites

- AWS CLI v2, signed in to the target account with an admin-capable **non-root** identity
  (IAM Identity Center / SSO profile recommended): `aws sts get-caller-identity`
- Terraform ≥ 1.10, Python 3.13 + pipenv, Node 20+
- `flashpoll.dev` as an active zone in **Cloudflare**, and a Cloudflare API token scoped to
  that zone with **Zone → DNS → Edit** and **Zone → Zone → Read**
  (My Profile → API Tokens → Create Token). Export it before running Terraform:

  ```bash
  export CLOUDFLARE_API_TOKEN=...
  ```

  Terraform creates the ACM validation records and the `flashpoll.dev` / `www` CNAMEs to
  CloudFront. Before the first apply, delete any existing records at the apex or `www` in
  the Cloudflare dashboard (they'd conflict), and if the zone has CAA records, make sure one
  allows `amazon.com`.

  The records are **DNS-only (grey cloud)**. Don't switch them to proxied: CloudFront would
  then see Cloudflare's IPs instead of voters', which breaks one-vote-per-network.

### 1. State bucket (once per account)

```bash
cd infrastructure/bootstrap
terraform init
terraform apply          # prints state_bucket = "flashpoll-tfstate-<account-id>"
```

This stack keeps its own small state file locally (git-ignored). Losing it is harmless;
the bucket is protected from `destroy`.

### 2. Initialise the main stack

```bash
cd infrastructure
cp backend.hcl.example backend.hcl         # put the bucket name from step 1 in it
cp terraform.tfvars.example terraform.tfvars   # set budget_alert_email (see "Cost")
terraform init -backend-config=backend.hcl
git add .terraform.lock.hcl                # commit the provider lock file
```

### 3. Build the API package

```bash
scripts/build_lambda.sh                    # from the repo root -> backend/dist/lambda.zip
```

### 4. Apply

```bash
cd infrastructure
terraform plan -out tfplan
terraform apply tfplan
```

Expect 5–15 minutes: the ACM certificate validates through DNS, then CloudFront deploys
globally.

If the function URL step fails with a `PublicPolicyException`, the account blocks public
Lambda resource policies; that setting has to allow the function URL's policy.

### 5. Publish the frontend

```bash
scripts/deploy_frontend.sh                 # from the repo root
```

### 6. Smoke test

```bash
curl -s https://flashpoll.dev/api/health                     # {"status":"ok"}
curl -s "$(terraform -chdir=infrastructure output -raw api_endpoint)api/health"
                                                             # 403 forbidden (no origin secret)
                                                             # (the function URL already ends in "/", hence no slash before api)
curl -sI https://www.flashpoll.dev/p/test | grep -i location # 301 -> https://flashpoll.dev/p/test
curl -sI https://flashpoll.dev/ | grep -i strict-transport   # HSTS header present
```

Then in a browser: create a poll, vote from a second browser, open the admin link, close
and delete it.

Retro boards (replace the ID with one you created):

```bash
B=https://flashpoll.dev/api/boards/<boardId>
H='curl -s -o /dev/null -D -'                      # GET, print headers (the API has no HEAD routes)
$H $B | grep -iE 'cache-control|x-cache'           # public, max-age=2; again within 2 s: Hit from cloudfront
$H -H 'X-Voter-Token: smoke-test-token-1234' $B/me | grep -i cache-control   # no-store
$H "$B?fresh=x1" | grep -i x-cache                 # Miss from cloudfront
```

---

## Day-to-day

| Change | Command |
|---|---|
| Backend code | `scripts/build_lambda.sh && terraform -chdir=infrastructure apply` |
| Frontend code | `scripts/deploy_frontend.sh` |
| Infrastructure | `terraform -chdir=infrastructure plan`, then `apply` |
| API logs | `aws logs tail /aws/lambda/flashpoll-prod-api --follow` |

## Staging

A second copy of the stack at `staging.flashpoll.dev`, in its own Terraform **workspace**
(state at `env:/staging/flashpoll/terraform.tfstate` in the same bucket). Every resource name
carries the environment (`flashpoll-staging-*`), and a guard refuses to plan
`environment = "staging"` in any workspace but `staging` (or prod outside `default`).

Its DynamoDB tables are **on-demand**: the always-free 25 RCU / 25 WCU is account-wide and
prod already uses 21 of it. A test session costs fractions of a cent, which still trips
prod's first-cent budget alert. Destroy staging when you're done.

```bash
cp infrastructure/staging.tfvars.example infrastructure/staging.tfvars
scripts/build_lambda.sh
cd infrastructure
terraform workspace select -or-create staging
terraform plan -var-file=staging.tfvars -out terraform.out
terraform apply terraform.out
cd .. && scripts/deploy_frontend.sh          # uploads to the selected workspace's bucket
```

Back to prod: `terraform workspace select default`. To remove staging:

```bash
cd infrastructure
terraform workspace select staging
terraform destroy -var-file=staging.tfvars
terraform workspace select default
terraform workspace delete staging
```

## Tearing down

```bash
cd infrastructure
terraform apply -var table_deletion_protection=false
terraform destroy
```

## Cost: staying in the free tier

The stack is built to run on AWS's **always-free** allowances, which never expire:

| Service | Always-free allowance | How the stack stays inside it |
|---|---|---|
| Lambda | 1M requests + 400,000 GB-seconds / month | One function, 512 MB, arm64 |
| Lambda function URL | No charge beyond Lambda | Used instead of API Gateway, whose free tier is 12 months / sign-up credits only |
| DynamoDB | 25 RCU + 25 WCU + 25 GB / region | **Provisioned** 21 RCU / 21 WCU total across polls, votes and boards (on-demand is not covered) |
| CloudFront | 1 TB out + 10M requests + 2M function runs / month | Static assets cached at the edge |
| CloudWatch Logs | 5 GB ingestion / month | 7-day retention, no access logs |
| ACM, Budgets (first 2) | Free | |

What is **not** free:

- The yearly `.dev` domain renewal at Cloudflare (~$12). DNS on Cloudflare is free.
- **S3**: storage is a few hundred KB, so cents at most; it's only "free" during the
  12-month / credits period.
- Anything past the allowances above. Set `budget_alert_email`: it creates a budget that
  emails you on the **first cent** of actual spend, and when the month's forecast passes
  `monthly_budget_usd` ($1 by default).

Things to know:

- **The DynamoDB allowance is shared** by every provisioned table in the account and
  region. If the account has other tables, lower `dynamodb_capacity` so the total stays ≤ 25.
- **Provisioned capacity has a ceiling.** Roughly 2–5 votes/second sustained (burst capacity
  absorbs short spikes of a few hundred). Past that the API answers `503 busy` with
  `Retry-After` instead of failing. For a viral poll, switch
  `dynamodb_billing_mode = "PAY_PER_REQUEST"` (pay per request, cents per thousand votes).
- **Live results poll every 5 s**, so one open results page is ~720 requests/hour, against
  1M free Lambda requests a month.
- **Retro boards poll every 5 s too, but through CloudFront's cache.** The snapshot is cached
  for 2 s, so a board with 30 phones open costs about one Lambda call and one DynamoDB query
  every 2 s, not 6 a second. Idle pages slow to once a minute and hidden tabs stop. If that's
  still too much, raise `IDLE_REFRESH_MS` / `ACTIVE_REFRESH_MS` in
  `frontend/src/lib/useBoardRefresh.ts`.
- **New AWS accounts (created after 15 July 2025)** are on the credit-based Free plan, which
  ends after 6 months or when credits run out; the account then has to be upgraded to a paid
  plan to keep running. The always-free allowances above continue on the paid plan.
- **CloudFront flat-rate "Free" plan.** AWS also offers a $0/month CloudFront plan that
  bundles WAF, DDoS protection and Route 53 DNS for one distribution (1M requests, 100 GB).
  It's a console subscription, not Terraform, and its limits and feature restrictions should
  be checked in the console before switching — it may be the cheapest way to get WAF rate
  limiting (Phase 3).

## Not here yet

- **WAF** rate limits on votes and poll/board creation (Phase 3). Until then nothing caps
  request volume except DynamoDB's provisioned capacity and the boards' per-IP and
  per-participant write limits; the zero-spend budget alert is the tripwire.
- CloudWatch alarms and dashboards (Phase 3).
- CI/CD workflows (Phase 4).
- The origin secret lives in Terraform state and the Lambda's environment. Moving it to
  SSM Parameter Store / Secrets Manager with rotation is a reasonable Phase 3 item.
