# MOVE クラウド移行(Google Cloud Run 方式)

arigatoと同じ構成。**push → GitHubのマシンがビルド → Cloud Run(東京)に配置**。
PCの役割はコードを書いてpushするまで。

```
スマホのブラウザ(どこからでも)
   ↓ インターネット
Cloud Run(asia-northeast1) ← 1コンテナに2つ同居
   ├─ MOVEアプリ(Python)      : 画面配信/住所検索/比較API
   └─ GraphHopper(Java)       : 関東300MBの道路網でルート計算
GitHub: コード置き場 + ビルド機(Actions) + 道路網データ置き場(Release)
```

## 初回セットアップ

### ユーザーにやってもらうこと(Cloud Shellに貼るだけ)

GCPコンソール右上の「Cloud Shell」を開き、以下を貼り付けて実行
(`PROJECT=` は使うプロジェクトIDに変える。arigatoと同じプロジェクトでOK):

```bash
PROJECT=<プロジェクトID>
gcloud config set project $PROJECT
gcloud services enable run.googleapis.com artifactregistry.googleapis.com
gcloud artifacts repositories create move --repository-format=docker \
  --location=asia-northeast1 2>/dev/null || true
gcloud iam service-accounts create move-deployer 2>/dev/null || true
SA=move-deployer@$PROJECT.iam.gserviceaccount.com
for R in roles/run.admin roles/artifactregistry.writer roles/iam.serviceAccountUser; do
  gcloud projects add-iam-policy-binding $PROJECT --member serviceAccount:$SA --role $R --quiet >/dev/null
done
gcloud iam service-accounts keys create key.json --iam-account $SA
echo "===== 以下を全部コピーしてClaudeに渡す ====="
cat key.json
```

出力されたJSON(秘密鍵)をClaudeに渡す → ClaudeがGitHub Secretsに登録して初回デプロイまで実施。

### Claude側の作業メモ

```powershell
# Secrets登録(key.jsonはファイル経由で)
gh secret set GCP_SA_KEY < key.json
gh secret set GCP_PROJECT --body "<プロジェクトID>"
gh secret set MOVE_USER --body "<ログイン名>"
gh secret set MOVE_PASS --body "<パスワード>"
# あとは main に push すれば .github/workflows/deploy.yml が走る
```

## 日常の更新フロー

1. コードを直す → `git push` → 5分ほどで本番反映(何もしなくていい)
2. 進捗は `gh run watch` か GitHubのActionsタブ

## データ更新(道路網を新しくしたいとき)

ローカルで `preprocess_signals.py` → `import` を回して graph-cache を作り直し、
zipにして Release `graph-v1` のアセットを差し替え → 空push で再デプロイ。

## 費用の目安

- Cloud Run 1vCPU/2GiB・min-instances=1(常時1台温め): **月1,000〜2,500円程度**
  - リルートの応答を数秒に保つための設定。min-instances=0にすれば待機費用ゼロだが、
    初回アクセスとリルートに20〜40秒かかるようになる(ナビ用途では非推奨)
- Artifact Registry/転送: 数十円〜
- 将来Firestore(移動ログ蓄積)を足しても無料枠内で始められる

## セキュリティ

- URL全体をBasic認証で保護(MOVE_USER/MOVE_PASS)。スマホは初回に一度入れるだけ
- 正式なHTTPS(*.run.app)なので証明書警告なし・位置情報もそのまま動く
- 製品化時はBasic認証をアカウント制(Firebase Auth等)に置換する
