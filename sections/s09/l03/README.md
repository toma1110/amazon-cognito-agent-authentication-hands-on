# L03: GatewayのallowedClientsを照合する

Gatewayが許可するApp Clientと、tokenを発行したApp Clientが一致しているかを確認します。同じPool、同じIssuer、同じ`faq/status.read` Scope、同じ`client_credentials` grantを持つ対照Clientを専用Pool内に1つだけ作ります。変えるのはClient IDです。

## 実行

[共通手順](../README.md)で準備した専用環境をそのまま引き継ぎます。L03が未完了の場合に限り、次のコマンドを一度だけ実行します。`s09-state.json`にL03が完了済みと記録されている場合や、中断ロック・`started`状態が残る場合は再実行せず、共通READMEの確認手順に従います。

```bash
"$WORK_DIR/cli/bin/python" "$S09_DIR/diagnose.py" --account "$EXPECTED_ACCOUNT" \
  --work-dir "$WORK_DIR" --s07-dir "$S07_DIR" l03
```

## 結果の読み方

プログラムは対照用のApp Clientを用意し、Gatewayの `allowedClients` に元のM2Mクライアントだけが登録されていることを確認します。許可リストは変更しません。

- `same_pool_same_scope_different_client` は対照用のクライアントです。講義ではHTTP 403で、固定結果は返りませんでした。プログラムは401または403で `fixture_marker_observed` が `false` の場合に、元のクライアントでの確認へ進みます。
- `original_allowed_client_restored` は元のクライアントです。HTTP 200で、`mcp_is_error` が `false`、`fixture_marker_observed` が `true` となり、固定結果が返ったことを確認します。

## 画面に出る情報と手元に残る情報

実行結果にはクライアントID、Client Secret、トークンの値を表示しません。作業の進み具合を記録する `$WORK_DIR/s09-state.json` には、対照用クライアントの名前と、作成後に取得したIDが残ります。このファイルにClient Secretやトークンの値は保存しません。中身は表示・共有せず、作業フォルダーごと片付けまで残してください。

対照用のクライアントで401が返った場合、プログラムが最後まで進んでも、講義で観測した403とは区別します。401を含め、講義と違う結果が出た場合や途中で止まった場合は、再実行せず[共通手順](../README.md#想定外の結果と中断時の確認)を確認します。両方の結果と `case_complete` を確認したら、同じ環境で[第51講の手順](../l04/README.md)へ進みます。対照用クライアントは第53講まで残し、[第59講の片付け手順](../../s10/l04/README.md)で専用Poolと一緒に削除します。
