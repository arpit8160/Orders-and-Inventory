# Workshop Registration API

## Database configuration

Create a `.env` file in the project root with these settings:

```env
MONGODB_URL=<MongoDB Atlas connection string>
DATABASE_NAME=<database name>
SECRET_KEY=<random secret>
```

In MongoDB Atlas, open **Connect → Drivers** and copy the connection string for
your cluster. Replace the username, password, and database name placeholders
with your values. The host must be the real cluster hostname; a value such as
`cluster0.xxxxx.mongodb.net` is only a placeholder and cannot resolve in DNS.
URL-encode any special characters in the database username or password. Also
ensure your current IP address is allowed in the Atlas Network Access list.

Start the API from the project root:

```bash
uvicorn app.main:app --reload
```
