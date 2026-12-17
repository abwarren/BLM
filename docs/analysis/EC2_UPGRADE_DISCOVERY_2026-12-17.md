# EC2 upgrade — before-upgrade discovery and inventory (2026-12-17)

**Phase:** Phase 1 — Infrastructure Readiness (BLM Expert Plan §9).
**Branch:** `fix/persistence-drop-window-2026-11-23` (commit `fdebbf0`).
**Method:** read-only AWS API calls (profile `capetown`, region `af-south-1`) plus read-only host inspection. No instance was created, resized, stopped or terminated.

## 1. Host role map

| Host | Kind | Role | BLM services |
|---|---|---|---|
| `portable-ubuntu` | Local machine (not EC2; no IMDS) | **Production** | `blm-server` (user unit, active), `blm-collector` (user unit, active), Ollama (system unit, enabled, active) — model `qwen2.5:7b` + `qwen2.5:0.5b` (no `blm-expert`) |
| `blm-stage-cpt` (EC2) | EC2 t3.2xlarge | **Staging** | Ollama (system unit, enabled, active) — `blm-expert` (4.7 GB) + `qwen2.5-coder:7b` + `qwen2.5:0.5b`; no BLM collector/server |
| `blm-windows-t3-medium` (EC2) | EC2 t3.medium | Legacy Windows (small) | None observed (RDP security group) |

Important: production BLM does NOT currently run on EC2. It runs on the local `portable-ubuntu` machine. The EC2 staging instance holds the BLM-tuned 7B model (`blm-expert`) and is the only host with the 16-vCPU target candidate tested for availability. Any "migration to EC2" is therefore a real architectural move of production data (60 GB `blm_pokerbet.db`, 16 GB `blm_metrics_clean.db`) and services, not a resize of an existing production instance.

## 2. EC2 instance inventory (af-south-1)

### Instance A — staging (the candidate for upgrade/reuse)

| Field | Value |
|---|---|
| Instance ID | `i-0d6c4d01114f52bf4` |
| Name tag | `blm-stage-cpt` |
| Type | `t3.2xlarge` |
| vCPU | 8 |
| RAM | ~32 GB |
| State | running |
| AZ | `af-south-1a` |
| Region | `af-south-1` |
| OS | Ubuntu 24.04 LTS (kernel 7.0.0-1017-aws) |
| Launch time | 2026-12-17T16:55:58Z |
| IAM instance profile | `arn:aws:iam::...:instance-profile/blm-stage-s3-profile` (role `blm-stage-s3-role`) |
| Role permissions | S3 read/write on `blm-overflow-243047261878-afsouth1` + `AmazonSSMManagedInstanceCore` (SSM). S3-only; no EC2 management |
| Security group | `sg-0d1b90ed2c6131f06` (`blm-stage-cpt`): TCP 80/443 from 0.0.0.0/0; TCP 22 and 8090 from operator IP `196.61.103.3/32` |
| EBS volume | `vol-07e854ea322adb1a5`, 200 GB, gp3, 3000 IOPS, 125 MB/s, encrypted, DeleteOnTermination=false |
| Partitions | 29 GB root (`/`, 93% used, 2.1 GB free); 170 GB data (`/srv/blm/data`, 4% used, 161 GB free) |
| Tag `Purpose` | `staging-no-betting` |

### Instance B — legacy Windows (do NOT terminate per directive)

| Field | Value |
|---|---|
| Instance ID | `i-08829344dcbd17e0c` |
| Name tag | `blm-windows-t3-medium` |
| Type | `t3.medium` |
| vCPU | 2 |
| RAM | 4 GB |
| State | running |
| AZ | `af-south-1a` |
| Launch time | 2026-12-15T01:06:13Z |
| IAM instance profile | none |
| Security group | `sg-0735c5ba6b89da42a` (`blm-win-rdp`) |
| EBS volume | `vol-036c2ea832af62549`, 50 GB, gp3, 3000 IOPS, 125 MB/s, unencrypted, DeleteOnTermination=true |
| Tag `Purpose` | (none) |

No other EC2 instances exist in `af-south-1` under this account.

## 3. Production host (local, not EC2)

| Field | Value |
|---|---|
| Hostname | `portable-ubuntu` |
| OS | Ubuntu 24.04 LTS (kernel 6.8.0-155-generic) |
| vCPU | 8 |
| RAM | 23 GB (15 GB used, 7.8 GB available, 5.8 GB swap used of 11 GB) |
| Disk | 233 GB root (`/dev/sdb3`, ext4, 99% used, ~1.9 GB free) + 931 GB secondary (`/dev/sda1`, unmounted/unused) |
| BLM production data | `blm_pokerbet.db` 60 GB; `blm_metrics_clean.db` 16 GB; plus smaller DBs |
| Services | `blm-server` (user unit, active), `blm-collector` (user unit, active); `blm-data-guard` inactive |
| Ollama | system unit, enabled, active; Restart=always; models `qwen2.5:7b` + `qwen2.5:0.5b` (no `blm-expert`) |

## 4. AWS permissions (operator)

- Operator identity: `arn:aws:iam::243047261878:user/abwarren` (profile `capetown`, region `af-south-1`).
- The `default` AWS profile has invalid credentials (`InvalidClientTokenId`) — do not use it.
- The operator profile can describe instances, volumes, instance types, offerings, pricing, IAM and security groups. Provisioning/resizing is therefore possible with the operator profile, but the instance-level role is S3-only (so any new instance that needs EC2 self-management must use a broader role, or management must be done from the operator's machine).
- EC2 instances launched under the existing S3-only role cannot manage themselves. A production instance should use an instance profile with at least SSM + (if needed) S3, and EC2 management should be performed by the operator from their machine.

## 5. 7B model status (24/7)

- Staging EC2: `blm-expert` (BLM-tuned, 4.7 GB) + `qwen2.5-coder:7b`, served by Ollama system unit, enabled + Restart=always, active. Inference verified this session. **This is the BLM Expert 7B running 24/7.**
- Production (portable-ubuntu): `qwen2.5:7b` (generic, 4.7 GB) served by Ollama system unit, enabled + Restart=always, active. No `blm-expert` model. The BLM-tuned model is not present on production.
- Disk headroom on staging: root 93% (2.1 GB free) — tight; the 170 GB data partition has 161 GB free. Do not pull large models onto the root partition.

## 6. Candidate target instance types (verified available in af-south-1, all AZs)

| Type | vCPU | RAM | On-demand price (USD/hr, Linux, Cape Town) | Approx. monthly (24/7) |
|---|---:|---:|---:|---:|
| `m7i.4xlarge` | 16 | 64 GB | 1.0668 | ~779 |
| `m6i.4xlarge` | 16 | 64 GB | 1.0160 | ~742 |
| `r6i.4xlarge` | 16 | 128 GB | 1.3440 | ~981 |
| `c7i.4xlarge` | 16 | 32 GB | (not priced here; below 64 GB target) | — |

Availability: `m7i.4xlarge`, `m6i.4xlarge`, `r6i.4xlarge` are offered in `af-south-1a`, `af-south-1b`, `af-south-1c`.

Recommendation per the directive: `m7i.4xlarge` (16 vCPU, 64 GB) — preferred for simultaneous analytics, RAG and LLM inference. `r6i.4xlarge` is the higher-memory option (128 GB) if budget permits and memory headroom is prioritised.

## 7. Storage sizing

Current measured demand:
- Production DBs: `blm_pokerbet.db` 60 GB + `blm_metrics_clean.db` 16 GB + smaller DBs (~1 GB) = ~77 GB and growing.
- Models: ~5 GB (7B at Q4/Q5) × 2–3 variants = ~15 GB.
- OS + application + logs + swap + working space: ~30 GB.
- Recommended: 300 GB gp3 (or larger) encrypted EBS for the new instance, split as ~50 GB root + ~250 GB data, with IOPS/throughput sized (gp3 baseline 3000 IOPS / 125 MB/s; raise if benchmarks show need). Keep a separate data volume so root pressure never recurs.

## 8. Monitoring plan (to configure after provisioning)

- CPU, memory, disk capacity, disk I/O, swap (not RAM replacement), load average.
- Service health: Ollama (enabled, Restart=always), BLM server, BLM collector, BLM data-guard.
- Disk-pressure alert at 80% (production currently at 99% with no alerting effective).
- Automated backups of EBS (snapshots) and DBs; restore test.

## 9. Blockers / authorization required

1. **Cost authorization:** a 16 vCPU / 64 GB instance costs ~USD 779/month (m7i.4xlarge, on-demand, 24/7). Reserved/Spot would reduce this. Explicit owner authorization is required before creation.
2. **Architecture decision:** production BLM runs on a local machine, not EC2. Migrating it to EC2 means moving 77 GB of databases and switching service endpoints. This is a migration project, not a resize. It needs a defined cutover plan and rollback.
3. **Backup gate:** no verified backup/restore test exists yet (Phase 1 deliverable). Do not migrate before a restore test passes.
4. **Disk gate (production):** production root is at 99%. Resolve disk pressure or migrate data to the 931 GB secondary drive before any heavy work.
5. **Torn DB:** `blm_pokerbet.db` is malformed; salvage rebuild is operator-gated and stops services for ~1.5–2.5 h.
6. **Instance role:** new instance should use an instance profile with SSM (and S3 if needed), not the S3-only role, or management stays operator-side.

## 10. Ready-to-run provisioning command (NOT executed)

The following is provided for the operator to run after authorization. It creates a new instance; it does NOT modify or terminate any existing instance.

```
# Launch a new m7i.4xlarge in af-south-1a (Ubuntu 24.04 LTS AMI to be selected)
aws ec2 run-instances \
  --region af-south-1 --profile capetown \
  --image-id <UBUNTU_24.04_LTS_AMI_ID> \
  --instance-type m7i.4xlarge \
  --key-name <KEY_PAIR_NAME> \
  --security-group-ids sg-0d1b90ed2c6131f06 \
  --iam-instance-profile Name=blm-stage-s3-profile \
  --block-device-mappings 'DeviceName=/dev/sda1,Ebs={VolumeSize=50,VolumeType=gp3,Iops=3000,Throughput=125,Encrypted=true,DeleteOnTermination=false}' \
  --tag-specifications 'ResourceType=instance,Tags=[{Key=Name,Value=blm-prod-16vcpu},{Key=Project,Value=BLM},{Key=Owner,Value=abwarren}]' \
  --count 1
```

Then attach a separate 250 GB gp3 data volume, mount it at `/srv/blm/data`, install Ollama, restore databases from verified backup, and run the migration checklist in `docs/analysis/MIGRATION_PREP_2026-12-17.md`.

**No provisioning was performed this session.** Awaiting explicit owner authorization (cost + migration scope).
EOF
echo created