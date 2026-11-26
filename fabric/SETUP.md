# Fabric setup

Follow these steps once per workspace. You do everything here yourself in the Fabric portal and GitHub; no credentials
are ever stored in this repo.

## 1. Check the tenant settings

Open **Settings (gear) → Admin portal → Tenant settings**. Under **Git integration**, make sure these are enabled:

- *Users can synchronize workspace items with their Git repositories*
- *Users can synchronize workspace items with GitHub repositories*

If you can't open the Admin portal, you aren't a Fabric admin on this tenant. Ask the admin, or check whether the
options already appear in step 4.

## 2. Create the workspace

1. **Workspaces → New workspace**, name it `ws-smartcampus-dev`.
2. Under **Advanced → License mode**, choose **Trial** (your trial capacity).
3. Leave the workspace **empty**. Git integration must sync into an empty workspace the first time.

## 3. Create a GitHub token

On GitHub: **Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token**.

- **Repository access:** *Only select repositories* → `Sri0401/processing27`
- **Permissions → Repository permissions → Contents:** *Read and write* (Metadata: read-only is added automatically)
- Expiry: 60–90 days, to match the trial

Copy the token. You paste it only into Fabric, in the next step.

## 4. Connect the workspace to the repo

In `ws-smartcampus-dev`: **Workspace settings → Git integration → GitHub**.

1. **Add account**: give it a display name, paste the token, and set the repository URL to
   `https://github.com/Sri0401/processing27`.
2. **Connect**, then choose:
   - **Branch:** `main`
   - **Git folder:** `fabric/workspace`
3. **Connect and sync.** Fabric sees the items in the folder and creates the three notebooks in the workspace.

## 5. Create the lakehouses

**New item → Lakehouse**, twice: `lh_bronze` and `lh_silver`. Keep **Lakehouse schemas** ticked (the default) on both;
the Silver notebooks read `lh_bronze.dbo`.

Check that the environment uses **Runtime 1.3** (Workspace settings → Data Engineering/Science → Spark settings).

## 6. Run Bronze

1. Upload the four estates Parquet files from `data/synthetic/` to `lh_bronze` → **Files → landing/estates**. If yours
   were generated before this change, run `make synthetic` first: older `work_order.parquet` files use nanosecond
   timestamps, which Spark can't read.
2. Open `nb_bronze_ingest`. In the Explorer pane choose **Add data items → Existing data source → lh_bronze**, so that
   it becomes the default lakehouse.
3. **Run all.** The first run downloads about 210 MB and writes about 28M meter rows across all BDG2 sites. Expect it
   to take a few minutes.
4. The last cell should show seven `load_log` rows, including `meter_reading` with 28,169,743.

## 7. Run Silver

1. Open `nb_silver_telemetry`, attach **lh_silver** as its default lakehouse, and **Run all**. Expect 147 buildings,
   17,500 weather rows, 4,389,729 readings and 0 rejects.
2. Do the same with `nb_silver_estates`. Expect 1,136 assets, 2,272 surveys, 9,733 work orders and 1,470 accessibility
   checks.
3. The last cell of each shows the data quality results; every row should have `passed = true`.

If a notebook can't find the Bronze tables, set `bronze_schema` in its parameters cell to the name Fabric shows for
`lh_bronze` (for example `lh_bronze.dbo`, or `lh_bronze` if schemas were left off).

## 8. Commit back to Git

Open **Source control** (top bar). You'll see `lh_bronze` and `lh_silver` (new), and the three notebooks (changed: they
now record their default lakehouse). Commit them with a message such as *"Add lakehouses; attach notebooks"*.

Fabric commits directly to `main`. Run `git pull` locally before editing anything under `fabric/`.

## Working loop

| Change made in... | Then |
|---|---|
| Fabric (UI) | Commit in **Source control**, then `git pull` locally |
| This repo (local edits) | Push to GitHub, then **Source control → Update all** in Fabric |

Never edit the same item in both places at once, or you'll have to resolve a conflict in Fabric.
