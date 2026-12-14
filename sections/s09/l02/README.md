# L02: Client SecretとScopeの差を切り分ける

今回はClient Secretの有無によるCognitoの応答を比べます。Scopeは[第33講の公開版で記録した実測](https://github.com/toma1110/amazon-cognito-agent-authentication-hands-on/blob/9df914c9723ef43a4b34d1c01f43cc5c2187f688/sections/s06/l05/README.md#L239-L250)を参照します。Client Secret、アクセストークン、OAuth応答本文は表示・保存しません。

## 実行

共通準備が未完了の場合は、[共通手順](../README.md)で準備してからここへ戻ってください。

準備済みなら同じ`WORK_DIR`と専用環境を引き継ぎ、作り直しません。`s09-state.json`にL02が完了済みと記録されている場合、またはL02をすでに実行した場合は、次のコマンドを再実行しないでください。中断ロックや`started`状態が残る場合は追加要求を送らず、共通READMEの確認手順に従います。

`S09_COMMIT`は共通READMEの取得ブロックに固定されています。講義ページや補足リンクのURLから番号をコピーして置き換えないでください。

L02が未実施で、共通準備が済んだら、次のコマンドを一度だけ実行します。

```bash
"$WORK_DIR/cli/bin/python" "$S09_DIR/diagnose.py" --account "$EXPECTED_ACCOUNT" \
  --work-dir "$WORK_DIR" --s07-dir "$S07_DIR" l02
```

## 結果の読み方

実行結果は次の順に表示されます。

- **Scopeの実測**　[第33講の公開版](https://github.com/toma1110/amazon-cognito-agent-authentication-hands-on/blob/9df914c9723ef43a4b34d1c01f43cc5c2187f688/sections/s06/l05/README.md#L239-L250)では、同じM2MトークンによるローカルAPIの更新状況読み取り（`faq/status.read`）がHTTP 200、検索（`faq/search`）がHTTP 403でした。`new_scope_probe_sent=false`は、この比較のための追加要求を送っていないことを示します。この講義ではScope比較の要求を新しく送りません。
- **Client Secretなし**の場合、CognitoのトークンエンドポイントがHTTP 400、`invalid_client`を返した実測例です。
- **正しいClient SecretとScope**の場合、CognitoのトークンエンドポイントがHTTP 200を返した実測例です。

実習プログラムの出力にはHTTP状態とリクエストIDの欄があり、拒否応答にはOAuthエラー分類も含まれます。トークン、Client Secret、応答本文は表示・保存されません。この講義では、失敗要求と成功トークン要求を各1件だけ送り、再試行しません。確認できたら、同じ環境のまま[第50講の手順](../l03/README.md)に進みます。
