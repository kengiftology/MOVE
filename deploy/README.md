# MOVE クラウド移行手順(PCからの独立)

これを実行すると、家のPCなしで、どこからでもスマホでMOVEが使えるようになる。
証明書警告も消える(正式なHTTPS)。位置情報・ナビ・リルートが移動中も全機能動作する。

## ユーザーにやってもらうこと(1回だけ)

1. VPSを契約する(推奨: さくらのVPS 4GB か ConoHa VPS 4GB、OSは Ubuntu 24.04)
2. 契約後に分かる「IPアドレス」と「SSH鍵(またはrootパスワード)」を伝える

以降の作業(下記)は全部Claudeがやる。

## デプロイ作業(Claude用メモ)

```bash
# 1. サーバー初期設定
ssh root@<IP>
apt update && apt install -y docker.io docker-compose-v2
ufw allow 22,80,443/tcp && ufw enable

# 2. ファイル転送(PCから。graph-cacheは構築済みを送って再インポートを避ける)
scp -r MOVE/poc/app MOVE/poc/custom_models MOVE/deploy root@<IP>:/opt/move/
scp MOVE/poc/graphhopper-web-11.0.jar root@<IP>:/opt/move/poc/
scp -r MOVE/poc/graph-cache root@<IP>:/opt/move/poc/          # 約300MB
scp MOVE/poc/data/signals.csv root@<IP>:/opt/move/poc/data/   # 信号データ
# ディレクトリ構成: /opt/move/{poc/{app,custom_models,graph-cache,data,jar}, deploy}

# 3. ドメインとパスワード設定(/opt/move/deploy/.env)
#    ドメインを買わなくても <IPのハイフン区切り>.sslip.io でLet's Encryptが通る
#    例: IPが 203.0.113.50 → 203-0-113-50.sslip.io
MOVE_DOMAIN=203-0-113-50.sslip.io
MOVE_USER=kengo
MOVE_HASH=$(docker run --rm caddy:2 caddy hash-password --plaintext '<好きなパスワード>')

# 4. 起動
cd /opt/move/deploy && docker compose up -d

# 5. スマホから https://203-0-113-50.sslip.io を開く(警告なし)
#    → ユーザー名/パスワードを一度入れる → ホーム画面に追加
```

## 設計メモ

- 公開範囲: Caddyのbasic_authで全体をパスワード保護(本人+家族用。製品化時はアカウント制に置換)
- graph-cacheはポータブルなのでローカルで構築してアップロードする(VPSでの再インポート不要、メモリも節約)
- アプリの自己署名HTTPS(8443)はクラウドでは未使用(CaddyがTLS終端)。PCローカル運用と同じコードのまま動く
- 更新方法: ファイルをscpし直して `docker compose restart app`(index.htmlは再起動すら不要)
- 月額目安: VPS 4GBで1,700〜3,300円。将来ユーザーが増えたらメモリ増強はグラフの地域拡大時のみ必要
