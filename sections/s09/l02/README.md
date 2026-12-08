# L02: Client SecretとScopeの差を切り分ける

L02では、M2M Client SecretをHTTP Basicで送らない要求と、正しいSecret・Scopeでの要求を、同じ専用Cognito Poolのtoken endpointで比べます。tokenやSecret、OAuthの応答本文は表示・保存しません。

Scopeの実測は追加要求を送らず、[第6章の検証 #600](https://github.com/toma1110/udemy5/issues/600)を引き継ぎます。同じM2M tokenを使ったローカルAPIでは、`faq/status.read`の更新状況読み取りがHTTP 200、許可されていない`faq/search`検索がHTTP 403でした。これはCognito token endpointのscope拒否ではなく、ローカルAPIでのScope判定です。

## 実行

共通の[`sections/s09/README.md`](../README.md)で、S07の専用fixtureをprovisionし、AWSアカウント・Pool・domain・Clientを確認してください。S07の`test`は実行しません。その後、次のコマンドを1回だけ実行します。

```bash
"$WORK_DIR/cli/bin/python" "$S09_DIR/diagnose.py" --account "$EXPECTED_ACCOUNT" \
  --work-dir "$WORK_DIR" --s07-dir "$S07_DIR" l02
```

## 確認する結果

- Secretを送らないClient Credentials要求が拒否されること。runnerは許可されたOAuthエラー分類とHTTP状態だけを表示します。
- 同じ専用Clientへ正しいSecretとScopeを使うとHTTP 200になること。
- Secretを含むAuthorization header、token応答、エラー本文が出力やstateへ残らないこと。

この失敗要求は1件、成功token要求は1件です。再試行はせず、完了済みのL02を再実行しません。Scopeに関する説明には上記#600の観測を使い、このケースでScopeを追加要求したとは記録しません。
