# Logs in with a refresh token, so that you don't have to enter a Steam Guard code every time.
# The first run uses the password and prints the token, put that line into your .env file.
# The token gives access to the account until it expires, so keep it as safe as the password.

import os

import steam

refresh_token = os.getenv("STEAM_REFRESH_TOKEN")


class MyClient(steam.Client):
    async def on_ready(self) -> None:
        print("Logged in as", self.user)
        if not refresh_token:
            print(f"STEAM_REFRESH_TOKEN={self.refresh_token}")
        await self.close()


client = MyClient()
if refresh_token:
    client.run(refresh_token=refresh_token)
else:
    client.run(os.environ["STEAM_USERNAME"], os.environ["STEAM_PASSWORD"])
