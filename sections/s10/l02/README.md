# M2Mの新規発行を止め、発行済みトークンに対応する

Amazon Cognitoの `client_credentials` で取得するのはアクセストークンです。利用者のサインインセッションを保つリフレッシュトークンは返りません。そのため、リフレッシュトークンを指定する `RevokeToken` や `/oauth2/revoke` は、このM2Mアクセストークンを直接失効させる手段にはなりません。これらは、リフレッシュトークンから発行された利用者セッションのトークンを失効させます。 [トークンエンドポイント](https://docs.aws.amazon.com/cognito/latest/developerguide/token-endpoint.html) · [失効エンドポイント](https://docs.aws.amazon.com/cognito/latest/developerguide/revocation-endpoint.html) · [利用者セッションの失効](https://docs.aws.amazon.com/cognito/latest/developerguide/token-revocation.html)

## 漏えいしたシークレットでの新規発行を止める

Client Secretが漏れた場合は、漏れた値によるクライアント認証を無効化し、必要なら新しい資格情報へ移行します。これで止まるのは、その資格情報を使った新しいトークンの取得です。すでに発行されたアクセストークンの署名や期限は変わりません。

## 発行済みトークンへの対応

JWTの署名、有効期限、発行元、Scopeをローカルで確認するだけのAPIは、Cognito側で利用者セッションを失効させたかどうかを自動では検出できません。APIは、承認済みの受入ポリシーで発行済みトークンの扱いを判断します。緊急時の運用手順に沿って、シークレットが漏えいしたApp ClientのIDに対し、API側で一時的に拒否する方法があります。

App Client ID単位で拒否すると、そのIDを持つ遮断前に発行されたトークンだけでなく、同じIDで新たに取得したトークンも拒否されます。対象の連携と利用者への影響を確認して適用し、代替クライアントへの移行や遮断解除の条件を決めてください。

API側で個別の拒否を設けない場合、発行済みアクセストークンは有効期限まで受け入れられる可能性があります。トークンの残り時間と、継続して受け入れる場合の影響を確認します。
