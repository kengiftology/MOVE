# MOVE 単一コンテナ(GraphHopper + アプリ)for Cloud Run
# ビルドはGitHub Actionsで実行(deploy/README-gcp.md参照)。
# 前提: ビルド前に poc/graph-cache/ がGitHub Releaseから展開済みであること。
FROM eclipse-temurin:21-jre-jammy

RUN apt-get update \
    && apt-get install -y --no-install-recommends python3 python3-pip curl \
    && rm -rf /var/lib/apt/lists/* \
    && pip3 install --no-cache-dir segno pillow cryptography

WORKDIR /move/poc

# GraphHopper本体は公式リリースから取得(リポジトリにJARを置かない)
ADD https://github.com/graphhopper/graphhopper/releases/download/11.0/graphhopper-web-11.0.jar \
    /move/poc/graphhopper-web-11.0.jar

COPY deploy/gh-config.yml   /move/poc/config.yml
COPY poc/custom_models      /move/poc/custom_models
COPY poc/data/signals.csv   /move/poc/data/signals.csv
COPY poc/graph-cache        /move/poc/graph-cache
COPY poc/app                /move/poc/app
COPY deploy/start.sh        /move/start.sh
RUN chmod +x /move/start.sh

ENV MOVE_GH_URL=http://localhost:8989
CMD ["/move/start.sh"]
