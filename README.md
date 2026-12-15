# Amazon Cognito 認証・認可ハンズオン

第2講では、下の準備項目を確認してください。最初の実習は第4章の第18講です。Cognitoの設定を確認し、第5章の第26講で手元のPCからFAQ APIを動かします。

AWS実習では東京リージョン `ap-northeast-1` を使い、実在の利用者やデータ、既存のPoolやGatewayは使いません。

## 開始前に用意するもの

- 実習で使うAWSリソースを作成・削除できる権限のある学習用AWSアカウント。ご自身で演習用に用意し、組織から指定がある場合はそのアカウントを使います
- 使用するアカウントにAWS IAM Identity Centerでログイン済みのセッション
- AWSマネジメントコンソールと、そこから開くCloudShell Bash
- AWS CLI v2。各READMEで追加のバージョン要件が指定されている場合はその条件に従います
- 第5章では、手元のWindows、macOSまたはLinux端末にPython 3.11以降とChrome。CloudShellだけで完結する手順ではありません
- 第6章では、Poolを作成する前に、CloudShellから固定版演習ファイルを取得し、README記載のチェックサムと照合すること

アクセスキーを作成したり、`aws configure` や `aws sso login` で別の認証情報を設定したりしません。作業前に、コンソールで使用する自分用の学習アカウントと東京リージョンを選んだことを確かめ、CloudShellのSTSに表示されるアカウントがそのアカウントと一致するかを確認してください。アカウントが一致しない場合や、リージョンが `ap-northeast-1` でない場合は、実習コマンドを実行せずに停止してください。アカウント番号、ARN、パスワード、Client Secret、認可コード、トークンはREADME、端末履歴、共有記録へ貼り付けません。shell trace (`set -x`) を有効にしないでください。

## 講義順に実習する

各リンクは配布する固定コミットの教材です。第4〜7章はそれぞれの実習講義内で専用環境を作成・確認・片付けてから次へ進みます。第9章から始める方は、第49講の行にある共通準備を先に確認してください。

| 順 | 講義（章・通し番号） | 実習と環境の扱い | 固定版README |
| ---: | --- | --- | --- |
| 1 | 第4章・第18講（S04 L04） | 専用User Poolと2種類のApp Clientを用意し、この講義内で片付ける | [第18講の手順](https://github.com/toma1110/amazon-cognito-agent-authentication-hands-on/blob/9320364f2e7bc7b7fcfe286a9267cd25cf21e3dd/sections/s04/l04/README.md) |
| 2 | 第5章・第26講（S05 L05） | PKCEでローカルFAQ APIを呼び、この講義内で専用Poolを片付ける | [第26講の手順](https://github.com/toma1110/amazon-cognito-agent-authentication-hands-on/blob/4a459416da10aa3c223d8c495a955e121fd54543/sections/s05/l05/README.md) |
| 3 | 第6章・第33講（S06 L05） | M2M tokenで更新状況を読み、この講義内で専用Poolを片付ける | [第33講の手順](https://github.com/toma1110/amazon-cognito-agent-authentication-hands-on/blob/481aaced3d4c2d0628513d22f979c0b9ac6a69de/sections/s06/l05/README.md) |
| 4 | 第7章・第38講（S07 L03） | Runtime、Gateway、Lambdaの境界を確認し、この講義内で環境を片付ける | [第38講の手順](https://github.com/toma1110/amazon-cognito-agent-authentication-hands-on/blob/a847005090088ce9c370a4f35860cc05d0b048ad/sections/s07/l03/README.md) |
| 5 | 第9章・第49講（S09 L02） | [共通準備](https://github.com/toma1110/amazon-cognito-agent-authentication-hands-on/blob/0a9f86757094edbd1c78954e1d7522c247f0077c/sections/s09/README.md)のあとSecret欠落とScope不一致を切り分ける。第53講まで使い、第59講で片付ける | [第49講の手順](https://github.com/toma1110/amazon-cognito-agent-authentication-hands-on/blob/0a9f86757094edbd1c78954e1d7522c247f0077c/sections/s09/l02/README.md) |
| 6 | 第9章・第50講（S09 L03） | allowedClients不一致を切り分ける | [第50講の手順](https://github.com/toma1110/amazon-cognito-agent-authentication-hands-on/blob/0a9f86757094edbd1c78954e1d7522c247f0077c/sections/s09/l03/README.md) |
| 7 | 第9章・第51講（S09 L04） | Discovery URLとHTTPS schemeを確認する | [第51講の手順](https://github.com/toma1110/amazon-cognito-agent-authentication-hands-on/blob/0a9f86757094edbd1c78954e1d7522c247f0077c/sections/s09/l04/README.md) |
| 8 | 第9章・第52講（S09 L05） | Runtime IDとARNを区別する | [第52講の手順](https://github.com/toma1110/amazon-cognito-agent-authentication-hands-on/blob/0a9f86757094edbd1c78954e1d7522c247f0077c/sections/s09/l05/README.md) |
| 9 | 第9章・第53講（S09 L06） | トークン期限とIAM権限不足を区別する | [第53講の手順](https://github.com/toma1110/amazon-cognito-agent-authentication-hands-on/blob/0a9f86757094edbd1c78954e1d7522c247f0077c/sections/s09/l06/README.md) |
| 10 | 第10章・第59講（S10 L04） | 第9章で使った環境を依存関係順に片付ける | [第59講の手順](https://github.com/toma1110/amazon-cognito-agent-authentication-hands-on/blob/0a9f86757094edbd1c78954e1d7522c247f0077c/sections/s10/l04/README.md) |

第9章の実習に進むときは、第38講で片付けた環境を引き継ぎません。第7章の教材を使う別の新しい専用環境を準備し、第49〜53講で引き継いで、第59講で片付けます。

## 準備・再開・片付けの補足

必要なときに、該当する講義の補足を開いてください。第26講ではパスワード、演習ファイルの順に確認します。第26講を中断した場合は、上の表から第26講の手順を開き、「中断後の再開」に進んでください。

- 第26講｜演習用パスワードと初回サインイン [パスワード準備の手順](https://github.com/toma1110/amazon-cognito-agent-authentication-hands-on/blob/c4fcf486f62abd2a52907e7ed7dc414e894a539d/sections/s05/l05/README.md#L135-L139)
- 第26講｜PCに演習ファイルを用意 [固定版ZIPの取得・展開](https://github.com/toma1110/amazon-cognito-agent-authentication-hands-on/blob/2b8c0645f6abf31839763e926adbac0f9f2c3449/sections/s05/l05/README.md#L146-L164)
- 第33講｜CloudShellから固定版ファイルを取得・照合 [取得手順](https://github.com/toma1110/amazon-cognito-agent-authentication-hands-on/blob/d79cd4d118655116d39662f3c50166fed0353a81/sections/s06/l05/README.md#L48-L87)
- 第9章｜教材の取得・展開をやり直す [第9章用に作った環境の作業ディレクトリと状態ファイルを使って再開](https://github.com/toma1110/amazon-cognito-agent-authentication-hands-on/blob/0a9f86757094edbd1c78954e1d7522c247f0077c/sections/s09/README.md#L28-L75)
- 第59講｜AWS側の完了記録から片付けを再開 [片付けの確認手順](https://github.com/toma1110/amazon-cognito-agent-authentication-hands-on/blob/0a9f86757094edbd1c78954e1d7522c247f0077c/sections/s10/l04/README.md#L7-L13)

## 環境を分けて引き継ぐ

第18講、第26講、第33講はそれぞれ別の専用Poolと状態ファイルを使い、講義内でその環境を片付けます。Poolを次の講義へ流用しません。第26講ではローカルPCで読み取り専用APIを動かし、Chromeから `localhost` で確認します。LANへの公開やポート転送はしません。第33講ではPool作成前に固定版演習ファイルを取得・照合し、補足の準備手順を使います。

第38講を独立して実習するときは、固定版READMEに沿って環境作成、比較、片付けまで行います。第9章では第38講で片付けた環境を使わず、同じ固定版教材で別の専用環境を新規作成します。教材の準備と環境作成まで行い、比較と片付けはせず、作業場所と状態ファイルを第49〜53講の5ケースに引き継ぎます。各ケースは順に一度ずつ実施してください。

第59講では、第9章で使った環境と状態ファイルを片付けます。第9章終了後は新しい要求を送らず、補足の完了記録とREADMEの手順を確認してください。第59講の手順2で `cleanup` を実行し、同じ実行で終了コードが0、`DEDICATED_AWS_CLEANUP_FINISHED=true` が表示され、停止表示がなければAWS側は完了です。手順3に従い、専用リソースの確認結果と管理シークレットの状態を記録してください。完了済みで作業フォルダーだけが残っている場合は、AWS側の操作を繰り返さず手順4へ進みます。ログやAPIへのアクセス拒否はリソース不在の証明になりません。状態ファイルがない、対象が一致しない、処理が中断した場合は、環境を作り直したり削除済みと推測したりせず、READMEの停止・確認手順に従います。

## 費用とデータの扱い

AWS利用料が発生することがあります。料金と見積りは各固定版READMEの記載と公式料金ページを確認してください。金額は実行量、アカウント条件、料金改定で変わり、事前見積りは請求額の保証ではありません。想定外の再試行を行う前に、作成済みリソースと追加費用を確認します。請求額をBillingで確認していない場合は「未確認」と扱ってください。

教材は架空の利用者とFAQデータを使います。秘密情報やトークンをファイルや共有記録に残さず、各実習が指定する専用リソースだけを操作してください。講義別READMEの手順が実行可能であることと、この案内が全実習を通して確認済みであることは別です。このルートREADMEは入口と環境の引き継ぎを案内するもので、通し実行済みの証明ではありません。
