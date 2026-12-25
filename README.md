# Reading List API

A REST API and web app for keeping track of the books you want to read, are reading and have finished. Add a book by its title and the app fills in the author, year, page count and cover from Open Library.

It was built to run on **Google Kubernetes Engine**, scaling between 2 and 10 pods with load, with its data in **MongoDB Atlas**.

![A shelf of books with covers, ratings and reading status](docs/screenshots/shelf.jpg)

**Built with:** Python, Flask, MongoDB, Docker, Kubernetes, JavaScript

## Try it locally

With [Docker](https://www.docker.com/products/docker-desktop/) installed:

```bash
docker compose up --build
```

Open <http://localhost:8080> and create an account with a made-up email. No cloud accounts or keys are needed.

To run the tests:

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
python -m pytest -q
```

## Security

| Risk | What the app does |
|---|---|
| Stolen database | Passwords are stored as salted bcrypt hashes, never in plain text |
| Password guessing | Five failed logins lock that email out for up to 15 minutes, across all pods |
| Finding out who has an account at login | A wrong email and a wrong password get the same message and do the same bcrypt work |
| Stolen session token | Logging out revokes the token straight away. Changing the password ends all other sessions |
| Reading someone else's data | Every book query is filtered by its owner, and other people's books return 404 |
| Script injection | Strict Content-Security-Policy, and API data is only inserted as text |
| Leaked database login | The app's Atlas user can only read and write its own database. It can't drop it or see others |
| Interception | HTTP redirects to HTTPS, with an HSTS header |

## Architecture

```
Browser
   |  HTTPS
   v
Google Cloud load balancer
   |
   v
2 to 10 Flask pods  <--  Horizontal Pod Autoscaler (50% CPU target)
   |            |
   v            v
MongoDB Atlas   Open Library API
```

Out-of-copyright books can be read in the app through the Internet Archive's viewer. If Open Library is down, books are still saved with just their title.

**Scaling under load:** during a load test the autoscaler went from 2 to 10 pods.

![Autoscaler output during a load test, showing 10 replicas](docs/screenshots/autoscaling.jpg)

## API

Everything is JSON. Endpoints marked "user" or "admin" need an `Authorization: Bearer <token>` header.

| Method | Path | Access | What it does |
|---|---|---|---|
| POST | `/api/auth/register` | anyone | Create an account |
| POST | `/api/auth/login` | anyone | Get a session token |
| POST | `/api/auth/logout` | user | Revoke the token |
| GET | `/api/search?q=dune` | user | Search Open Library |
| GET, POST | `/api/books` | user | List or add books |
| GET, PUT, DELETE | `/api/books/<id>` | user | View, update or remove a book |
| GET, PUT, DELETE | `/api/users/me` | user | Manage your account |
| GET | `/api/users` | admin | List accounts |
| DELETE | `/api/users/<id>` | admin | Remove an account |
| GET | `/health`, `/health/db` | anyone | Health checks |

## Deploy to Google Kubernetes Engine

This creates resources that cost money, so follow the clean-up step when you finish. You need `gcloud`, `kubectl` and a MongoDB Atlas cluster.

1. **Database.** In Atlas, create a custom role with only `find`, `insert`, `update`, `remove`, `createCollection` and `createIndex` on the `readinglist` database, and a user with that role. Copy `.env.example` to `.env` and fill it in.
2. **Image.** Replace `PROJECT_ID` in `k8s/deployment.yaml` and below with your own.
   ```bash
   gcloud artifacts repositories create readinglist --repository-format=docker --location=europe-west1
   gcloud builds submit --tag europe-west1-docker.pkg.dev/PROJECT_ID/readinglist/api:v1 .
   ```
3. **Cluster and secrets.**
   ```bash
   gcloud container clusters create readinglist-cluster --zone europe-west1-b --num-nodes 2 \
     --machine-type e2-medium --enable-autoscaling --min-nodes 2 --max-nodes 3
   kubectl create secret generic readinglist-secrets --from-env-file=.env
   ```
4. **IP address and certificate.**
   ```bash
   gcloud compute addresses create readinglist-ip --global
   bash scripts/make_cert.sh "$(gcloud compute addresses describe readinglist-ip --global --format='value(address)')"
   ```
5. **Deploy.**
   ```bash
   kubectl apply -f k8s/deployment.yaml -f k8s/service.yaml -f k8s/hpa.yaml -f k8s/frontendconfig.yaml -f k8s/ingress.yaml
   ```

To see it scale, run `kubectl apply -f k8s/load-generator.yaml` and watch `kubectl get hpa --watch`.

**Clean up:**

```bash
kubectl delete ingress readinglist-ingress
gcloud container clusters delete readinglist-cluster --zone europe-west1-b
gcloud compute addresses delete readinglist-ip --global
```

## Known limitations

- The live deployment has been shut down to save costs.
- The certificate is self-signed, so browsers show a warning. A real service would use its own domain and a trusted certificate.
- Someone could lock another person out by failing their login on purpose. Limiting by IP address as well would help.
- Registering with an email that is already in use says so, which reveals that it has an account. Email verification would fix this.
- Atlas accepts connections from any IP address because cluster addresses change. A production setup would use a fixed outgoing IP or private networking.

## Background

This started as a cloud computing project for my MSc at Queen Mary University of London. I have since improved its login security and added a one-command local setup.
