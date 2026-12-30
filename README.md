---
title: RNG Extractors
emoji: 🚀
colorFrom: blue
colorTo: green
sdk: docker
pinned: false
---

# RNG Extractors

A web app that takes raw bits from a random number generator, runs them through 20 randomness extraction methods, and compares the results with statistical tests.

Live site: https://rne-tan.vercel.app

## What it does

- Accepts `.bin` files or `.txt` files of 0s and 1s
- Runs any of 20 extractors, including Toeplitz hashing, Trevisan, SHA-256 and Von Neumann
- Tests the output with NIST SP 800-22, TestU01, Dieharder and compression tests
- Measures entropy, bias and throughput
- Exports a PDF report and the extracted bits

NIST results need at least 1,000,000 bits after extraction. TestU01 and Dieharder need much larger files.

## Run it locally

You need Python 3.12 and Node.js.

Backend, from the project folder:

```
pip install -r backend/requirements.txt
cd backend
python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

Frontend, in a second terminal:

```
cd frontend
npm install
npm run dev
```

Then open http://localhost:3000. The frontend looks for the backend at `http://localhost:8000`. Set `NEXT_PUBLIC_API_URL` to use another address.

TestU01 and Dieharder are Linux programs. The Dockerfile installs both. On Windows, the backend runs them through WSL with Ubuntu, where they have to be installed separately.

## The seed file

The seeded extractors 2, 15 and 18 read their seed from `seed.hex`. The copy here is public. If you need the seed to be secret, replace it with your own.

## Credits

The original NIST test modules and desktop interface come from [randomness_testsuite](https://github.com/stevenang/randomness_testsuite) by stevenang, released under the MIT License.

## License

MIT. See [LICENSE](LICENSE).
