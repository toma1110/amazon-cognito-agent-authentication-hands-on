# 検証用環境を安全に片付ける

この手順は、第7章第3講の固定版が作成した専用環境を、依存関係を確認しながら片付けるためのものです。新しい環境は作りません。過去の検証結果は手順の根拠であり、あなたのAWS環境が削除済みである証明にはなりません。

対象は、同じAWSアカウントの東京リージョン（ap-northeast-1）で、第7章の固定版を使って自分が作成した専用の1組だけです。第4〜6章の実習は別の作業フォルダーと手順を使うため、ここでは削除しません。

## 1. 作業を止め、記録を確認する

第9章で使った環境の片付けを初めて行う方は、下の「実行前の確認」に進みます。すでに `cleanup` を実行した方は、そのときの記録を確認してください。

- **AWS側の片付けが完了している**　同じ実行で終了コードが `0`、出力に `DEDICATED_AWS_CLEANUP_FINISHED=true` があり、停止表示がない場合です。AWS側の操作は繰り返しません。元の作業フォルダーが残っていれば[手順4](#4-作業フォルダーを片付ける)へ進み、削除済みならその結果を記録して終了します。
- **途中で停止した**　元の端末で状態ファイルを残し、停止理由と対象の現在の状態を確認します。原因を解消し、同じ専用環境であることを確認できた場合に限り、下の「実行前の確認」から再開します。
- **完了したか分からない、または元の作業場所を特定できない**　記録を残し、担当者に確認してください。推測での再実行、フォルダーの削除、環境の作り直しは行いません。

### 実行前の確認

1. 新しいテスト要求やトークン要求を送りません。実行中のクライアントやプロセスを止め、CloudShellの既存端末を使います。
2. AWSコンソールで選んだ学習アカウントとリージョンが、実習時と同じであることを確認します。
3. 第7章の準備で設定した `WORK_DIR`、`SOURCE_DIR`、`EXPECTED_ACCOUNT` を同じ端末で使います。第9章では第7章の `test` を実行しないので、`outcomes.json` は不要です。作成時の `state.json` は必要です。

```bash
unset CHECKED_WORK_DIR
if [[ "${WORK_DIR:-}" =~ ^/tmp/u5-cog-s07-l03-i601-[a-zA-Z0-9]{6}$ &&
      "${SOURCE_DIR:-}" == "$WORK_DIR/source/sections/s07/l03" &&
      "${EXPECTED_ACCOUNT:-}" =~ ^[0-9]{12}$ && -x "$WORK_DIR/cli/bin/python" && -f "$SOURCE_DIR/integrated_runner.py" && -f "$WORK_DIR/state.json" ]]; then
  CHECKED_WORK_DIR="$WORK_DIR"
  printf '作業場所と必要なファイルを確認しました。\n'
else
  printf '必要な変数・固定ソース・実行環境・専用stateがありません。ここで停止してください。\n' >&2
fi
```

どれかが失敗した場合は先へ進みません。別の端末や別の作業フォルダーから値を流用したり、AWSリソース名から作業状態を推測したりしないでください。作業フォルダーや状態ファイルを先に削除しないでください。

## 2. 固定版のcleanupを実行する

第7章の固定版は、保存された専用状態のアカウント、リージョン、所有タグ、名前、ARNを照合してから削除します。照合できない対象や読み取りエラーがあれば停止し、状態ファイルを保持します。AWSのアクセス拒否や通信エラーは「存在しない」結果ではありません。

手順1で「作業場所と必要なファイルを確認しました」と表示されたら、同じ端末で次を一度だけ実行します。

```bash
unset CLEANED_WORK_DIR
if [[ -n "${CHECKED_WORK_DIR:-}" && "${WORK_DIR:-}" == "$CHECKED_WORK_DIR" &&
      "${SOURCE_DIR:-}" == "$WORK_DIR/source/sections/s07/l03" &&
      "${EXPECTED_ACCOUNT:-}" =~ ^[0-9]{12}$ && -f "$WORK_DIR/state.json" ]]; then
  unset CHECKED_WORK_DIR
  if cleanup_output=$("$WORK_DIR/cli/bin/python" "$SOURCE_DIR/integrated_runner.py" --account "$EXPECTED_ACCOUNT" --work-dir "$WORK_DIR" cleanup 2>&1); then
    cleanup_status=0
  else
    cleanup_status=$?
  fi
  printf '%s\n' "$cleanup_output"
  printf '終了コード=%s\n' "$cleanup_status"
  if [[ $cleanup_status -eq 0 ]] &&
     grep -Fxq -- 'DEDICATED_AWS_CLEANUP_FINISHED=true' <<< "$cleanup_output" &&
     ! grep -Eq '^(RUNTIME_CLEANUP_STOPPED|CONNECTED_RESOURCE_CLEANUP_STOPPED|INTEGRATED_EXERCISE_STOPPED)=' <<< "$cleanup_output"; then
    CLEANED_WORK_DIR="$WORK_DIR"
    printf 'cleanup完了を確認しました。\n'
  else
    printf 'cleanup未完了です。WORK_DIRとstate.jsonを保ち、ここで停止してください。\n' >&2
  fi
  unset cleanup_output
else
  unset CHECKED_WORK_DIR
  printf '手順1で確認した作業場所と一致しません。AWS側の片付けは実行していません。\n' >&2
fi
```

この固定版は依存関係に沿って、Runtimeと既定の DEFAULT エンドポイントを削除して完了を待ち、Runtimeの管理ワークロードID、専用ログ、実行ロール、コード用S3を確認・片付けます。その後、専用状態に対象の記録があるHarness、Gateway target、Gateway、OAuth資格情報プロバイダーとその管理シークレット、Lambdaと専用ログ、専用ロール、CognitoドメインとPoolを処理し、Gatewayの管理ワークロードIDを読み戻します。既定の DEFAULT はRuntime本体に属し、別に削除しません。

資格情報プロバイダーと管理シークレットは固定版が扱います。シークレットの値を表示、コピー、手動削除しないでください。対象の管理シークレットがあれば状態を読み戻します。不在なら何もせず、削除予約済みなら追加操作をしません。対象が残り、削除予約がなければ、ARNと所有タグを照合して7日間の復旧期間を指定した削除を予約し、予約状態を読み戻します。完了行に個別の結果は出ず、予約が今回か前回かも分かりません。削除予約は完全消去ではありません。

## 3. 完了結果を読み、記録する

停止表示がなく、同じ実行で次の両方を確認できたときだけ完了と記録します。

- 終了コードが 0
- 出力に DEDICATED_AWS_CLEANUP_FINISHED=true がある

出力に RUNTIME_CLEANUP_STOPPED、CONNECTED_RESOURCE_CLEANUP_STOPPED、INTEGRATED_EXERCISE_STOPPED がある、終了コードが0以外、または完了マーカーがない場合は完了扱いにしません。CloudShellを閉じず、WORK_DIRと状態ファイルを保ち、最初の停止理由と確認できた範囲を記録します。再実行の前に、同じ専用状態とリソースの現在状態を確認してください。リソースの不在を推測して先へ進まないでください。

完了行は、固定版が最後まで処理を終えたことを示します。個々のリソースの状態までは表示されません。実行日、リージョン、第7章で使用した固定版のコミットを控え、次の例を参考に、確認できた範囲を記録します。実リソースIDやARNは共有しません。

| 項目 | 記録の例 |
| --- | --- |
| 片付け処理 | 同じ実行で終了コード0、完了行あり、停止表示なし。処理完了 |
| 管理シークレット | 今回の片付け対象だと分かっていれば「不在または削除予約済み。画面からはどちらか不明」。対象かどうかも分からなければ「個別状態は未確認」 |
| Harness | 今回の実習では作成せず。固定版は対象の記録がなければ処理を省くため、「削除を確認」とは記録しない |
| Runtime、DEFAULT、Gateway、Lambda、S3、IAM、Cognito、管理ワークロードID、専用ログなど | 個別に読み戻した記録があるものは確認日と結果。残りは未確認 |
| 作業フォルダーと費用 | 手順4の後にフォルダーを削除できたかを追記。実請求額を調べていなければ「未確認」 |

管理シークレットについても、別に読み戻した記録があれば、その確認日と「不在」または「削除予約済み」を記録します。予約済みと分かっても、いつ予約したかは推測しません。内訳を知るために `cleanup` を繰り返したり、状態ファイルの中身を表示したりしないでください。

固定版は所有するリソースと専用ログを照合して削除します。予期しないロググループやアクセス拒否があれば、削除済みとは記録しません。S07の検証記録では、専用RuntimeとLambdaのロググループはいずれも0件でした。これはその検証時点の観測であり、あなたの環境での結果ではありません。

## 4. 作業フォルダーを片付ける

AWS側の完了と対象の確認が済むまでは、作業フォルダーを残します。確認後、秘密情報を含まない結果を記録してください。

- **この手順書の手順2を使った方**　成功時に `CLEANED_WORK_DIR` に今回の `WORK_DIR` が記録されます。値が空だったり、別の場所を指していたりする場合は、書き換えずに停止してください。
- **以前の第59講の手順でAWS側だけ片付けた方**　同じ端末で、当時の `WORK_DIR` と `SOURCE_DIR` が変わっておらず、そのフォルダーで行った同じ実行の終了コード0・完了行・停止表示なしを確認できる場合に限り、未設定の `CLEANED_WORK_DIR` に元の場所を記録します。この場合だけ `CLEANED_WORK_DIR="$WORK_DIR"` を実行します。どれか一つでも不明なら、状態を保って担当者に確認してください。

次に、[第38講のフォルダーを片付けるコマンド（151〜170行）](https://github.com/toma1110/amazon-cognito-agent-authentication-hands-on/blob/a847005090088ce9c370a4f35860cc05d0b048ad/sections/s07/l03/README.md#L151-L170)を開き、**`cd /tmp` から最後の `PY` まで**だけを実行します。その上にあるAWSの `cleanup` は実行しません。コマンドは専用フォルダーの場所、名前、所有者、権限、ソースの場所、状態ファイルを確認します。拒否されたら条件を緩めずに停止し、フォルダーを保ってください。今回のフォルダーが削除されたことを確認してから端末を閉じます。

state.json、トークン、Secret、アカウント番号、リソースID、ARN、未加工ログは教材や共有記録に貼り付けません。AWSリソースの不在確認と、AWS Billing and Cost Managementでの請求確認は別です。請求額を調べていない場合は「未確認」と記録してください。過去のS09実行でも実請求額は確認していません。利用料金やログ保存料金は実行量・アカウント条件によって変わります。 [Amazon Cognito料金](https://aws.amazon.com/cognito/pricing/) · [Amazon Bedrock AgentCore料金](https://aws.amazon.com/bedrock/agentcore/pricing/)

## 参照する固定教材と証跡

- [第7章第3講の操作手順（コミット a847005）](https://github.com/toma1110/amazon-cognito-agent-authentication-hands-on/blob/a847005090088ce9c370a4f35860cc05d0b048ad/sections/s07/l03/README.md)。実行コードは `947cbc7ffed6cdd91a3a519fc7db5b33443b12b5` です。
- [第9章 README](../../s09/README.md)

第9章の記録では、専用環境のcleanup後に別のAWS API読み戻しを行い、専用RuntimeとDEFAULT、Gatewayとtarget、資格情報プロバイダー、Lambda、IAMロール、S3、Cognito Poolとドメイン、App Client、管理ワークロードIDを確認しました。Runtime・Lambdaロググループは各0件で、一時作業領域も削除済みでした。これは2026年12月8日の特定の専用環境での結果です。第9章の同じ実行ではGateway要求9回、Cognito M2Mトークン要求7回でした。これらは履歴上の実測数であり、次の実行の上限や料金ではありません。AWSの実請求額は未確認です。
