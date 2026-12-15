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

## 次の講義に進む前に

最後の `case_complete` は処理が終わった印です。Secretの有無で結果が変わったかは、次の2行を順に見て判断します。

| 出力の `observation` | 講義で確認した値 |
| --- | --- |
| `cognito_missing_client_secret` | `http_status` が400、`oauth_error_category` が `invalid_client` |
| `cognito_valid_secret_and_scope` | `http_status` が200 |

`invalid_client` は[クライアント認証の失敗](https://docs.aws.amazon.com/cognito/latest/developerguide/token-endpoint.html)を示します。原因を絞るために、同じClient IDとScopeでSecretの有無だけを変えています。最初が400でもエラー分類が違う場合や、500が返った場合は、講義と同じ失敗を確認できていません。後の要求が200でも、最初の結果が講義と違うときや出力が途中で止まったときは再実行せず、[共通手順の「想定外の結果と中断時の確認」](../README.md#想定外の結果と中断時の確認)を確認してください。

2行が講義の結果と一致し、`case_complete` が出たら、同じ環境のまま[第50講の手順](../l03/README.md)に進みます。
