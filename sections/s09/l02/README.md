# L02: Client SecretとScopeの差を切り分ける

今回はClient Secretの有無によるCognitoの応答を比べます。Scopeについては第33講の実測結果を参照します。Client Secret、アクセストークン、OAuth応答本文は表示・保存しません。

## 実行

共通準備が未完了の場合は、[`sections/s09/README.md`](../README.md)の「ケースを一つずつ実行する」手前まで準備を進めて、ここへ戻ってください。共通手順の全ケース実行コマンドは使いません。

準備済みなら同じ`WORK_DIR`と専用環境を引き継ぎ、作り直しません。L02を実行済みの場合は、次のコマンドを再実行しないでください。

未準備の場合は、共通手順で専用環境を作成（provision）し、アカウント・Pool・domain・Clientを確認します。S07の`test`は実行しません。
`S09_COMMIT`は第49講の「ハンズオン手順」URLに含まれる40桁コミットを使い、共通手順の例示値はコピーしないでください。

L02が未実施で、共通準備が済んだら、次のコマンドを一度だけ実行します。

```bash
"$WORK_DIR/cli/bin/python" "$S09_DIR/diagnose.py" --account "$EXPECTED_ACCOUNT" \
  --work-dir "$WORK_DIR" --s07-dir "$S07_DIR" l02
```

## 結果の読み方

実行結果は次の順に表示されます。

- **Scopeの実測**　[第33講の実測結果](https://github.com/toma1110/amazon-cognito-agent-authentication-hands-on/blob/9df914c9723ef43a4b34d1c01f43cc5c2187f688/sections/s06/l05/README.md#L239-L250)では、同じM2MトークンによるローカルAPIの更新状況読み取り（`faq/status.read`）がHTTP 200、検索（`faq/search`）がHTTP 403でした。`new_scope_probe_sent=false`は、この比較のための追加要求を送っていないことを示します。
- **Client Secretなし**の場合、CognitoのトークンエンドポイントがHTTP 400、`invalid_client`を返した実測例です。
- **正しいClient SecretとScope**の場合、CognitoのトークンエンドポイントがHTTP 200を返した実測例です。

実習プログラムの出力にはHTTP状態とリクエストIDの欄があり、拒否応答にはOAuthエラー分類も含まれます。トークン、Client Secret、応答本文は表示・保存されません。この講義では、失敗要求と成功トークン要求を各1件だけ送り、再試行も完了済みL02の再実行もしません。確認できたら、同じ環境のまま第50講の「ハンズオン手順」（L03）に進みます。
