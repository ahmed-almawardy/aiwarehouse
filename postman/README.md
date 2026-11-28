# CatalogAI Postman regression suite

## Import

Import both `CatalogAI_Admin.postman_collection.json` and `CatalogAI_Staging.postman_environment.json` into Postman. Select **CatalogAI Staging** for a deployed staging host. For local testing through the recommended Nginx entrypoint, duplicate that environment and set `baseUrl` to `http://localhost:8080`. The collection default is also `http://localhost:8080`; it intentionally does not bypass Nginx on port 8000. Enter an existing Admin or Dev account in `adminEmail` / `adminPassword`.

Run the **Admin dashboard and catalog** folder first. Postman keeps the `aiw_session` HttpOnly cookie in its cookie jar after login. The product-list request captures a product ID and the first original/generated image IDs for later download checks. A product with at least one stored original and one generated image is required for both media-download checks; the barcode requests require a primary barcode.

For the photo-search request, set `queryImagePath` to a local image already represented in the catalog. The assertion checks the backend's configured 88% threshold and verifies that `image` points to `original_image.url`. If no candidate crosses the threshold, the endpoint must return an empty `products` array rather than leak weaker candidates.

## Optional end-to-end AI creation handshake

The optional folder makes real remote vision and image-generation calls and can incur provider costs. Set `runImageWorkflow=true`, provide a genuinely unmatched photo in `unmatchedImagePath`, and run the requests in order. The intended behavior is:

1. The agent prepares a product description and exactly three images, then returns `product_creation_pending` without saving a product.
2. A price-only reply still returns pending and requests quantity.
3. A quantity reply completes creation as a draft with the exact explicit price/quantity and three generated images.

The optional flow expects the catalog currency configured on the backend (this fixture uses EGP). The provider must produce three files and the parser must extract the explicit values. A failing provider should fail the test rather than be interpreted as successful coverage.

## CLI execution

Install Newman (`npm install --global newman`) and run:

```bash
newman run postman/CatalogAI_Admin.postman_collection.json \
  -e postman/CatalogAI_Staging.postman_environment.json \
  --env-var 'baseUrl=http://localhost:8080' \
  --env-var 'adminEmail=admin@example.com' \
  --env-var 'adminPassword=YOUR_TEST_PASSWORD' \
  --reporters cli,junit --reporter-junit-export newman-results.xml
```

Use a seeded non-production account and disposable test catalog. The optional AI folder remains skipped unless `runImageWorkflow=true`.


## Chat stock management and product activity reports (Admin/Dev only)

After running the administrator login request, run the **Chat stock management and product activity reports (Admin/Dev only)** folder. It creates a chat conversation, sends an explicit restock command, requests today's product activity report, then downloads PDF, Excel, and chart PNG artifacts. Set the `stockSku` collection/environment variable to a real disposable product SKU and ensure the account is Admin or Dev. The report requests require the PostgreSQL product audit migration to be installed and a configured chat model. For a particular date, set `reportDate` in the environment and use a chat message such as `Create a product changes report for 2026-11-14`; the backend also accepts `DD/MM/YYYY` and `DD Month YYYY`.
