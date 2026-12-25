# AI Warehouse — Product Identity & UI Rules

This is the contract for every UI change. Read it before touching a page, component or stylesheet,
and keep new work consistent with it. If something here is wrong or missing, update this file in the
same change rather than working around it.

## 1. Identity

| | |
|---|---|
| Product name | **AI Warehouse** (written `<span>AI</span> Warehouse`, the "AI" in the accent colour). Never "AIWarehouse" or "WarehouseAI" on screen. |
| Logo | `BrandMark.vue`: a warehouse drawn as a barcode (five bars under a gable roof; the middle one reads "i") on an accent tile, so it follows the theme. 40px in the two sidebars, 48px beside the name on Sign in and Create account. `public/` holds the same shape in the default theme's gold: `favicon.svg`, `favicon.ico` (16, 32 and 48px) and `apple-touch-icon.png`; change them together. `Sparkles` stands for AI features only. |
| Name | **AI Warehouse**, tagline "Powered by AI" / "مدعوم بالذكاء الاصطناعي" (a warehouse powered by AI, not a catalog). In code: `aiwarehouse` / `AIWarehouse` / `AIWAREHOUSE_`. |
| Areas | **Dashboard** (landing page; one filter on top drives every number, default: previous month → today) · **Products** and **Product inventory** are two plain menu items (not grouped) · menu groups: **Add stock** (Stock in, Received from merchants) · **Stock out** (Stock out, Withdrawals); the menu folds to an icon strip · **Products** (one row per variant in sortable columns: #, photo, name, barcode, category, price, quantity, availability, stock status; Admin/Dev can tick rows, Select all and Delete) · **Product inventory** (`/admin/productInventory`, Admin/Dev; a missing merchant can be created from a variant SKU row; **Import from link** fills Add product from an Amazon, Noon or Jumia page) · **Stock in** (Admin/Dev: add stock to a variant) · **Stock out** · **Received from merchants** (stock-in ledger) · **Withdrawals** (stock-out ledger) · **Merchants** · **Users** · **Internal chat** · **Product assistant** (`/assistant`). |
| Page titles | `<Page> — AI Warehouse` (for example `Dashboard — AI Warehouse`). |
| Personality | Calm, precise, premium. Quiet surfaces; colour is reserved for actions, status and data. |
| Voice (EN) | Short, plain and active: "Save changes", "Could not load the chat." No exclamation marks in system messages. |
| Voice (AR) | Professional **Egyptian Arabic** (عامية مصرية), like Egyptian banking and telecom apps. See the glossary in §8. |

## 2. Design tokens (never hard-code)

All colours come from `app/assets/css/theme.css`. A component must use the variables, never hex values,
so every theme (Aurum, Porcelain, Sapphire) works automatically.

- **Surfaces:** `--bg`, `--panel`, `--panel-2`, `--panel-3`. **Lines:** `--line`, `--line-strong`.
- **Text:** `--text`, `--muted`, `--muted-2`.
- **Accent:** `--accent`, `--accent-dark`, `--accent-soft`, `--accent-border`, `--accent-text`, `--accent-contrast`.
- **Status:** `--success|warning|danger` with their `-soft` backgrounds.
- **Sidebar:** `--sidebar`, `--sidebar-text`, `--sidebar-muted`, `--sidebar-active`, `--sidebar-accent`.
- **Charts:** `--chart-1` … `--chart-6`, in order. Received is `--chart-1` and sold is `--chart-2`.
- **Radius:** `--radius-xs 8` · `--radius-sm 10` (controls) · `--radius-md 14` · `--radius-lg 18` (cards) · `--radius-xl 24` (modals).
- **Shadows** use `--shadow-sm` for resting cards, `--shadow` for menus and `--modal-shadow` for dialogs.
- **Dialogs** share `--modal-surface` and a single blurred backdrop using `--modal-scrim` and `--modal-filter`. Keep fields and sticky headers opaque. Fullscreen photo and video viewers have a darker tint to keep controls legible. Reduced transparency, forced colors and browsers without blur get solid panels.
- **Flutter dialogs and sheets** use `showAppDialog` and `showAppSheet` in `lib/widgets/app_modals.dart` with the active theme's surface, shadow and barrier colors.
- **Motion:** `--dur-fast .16s` (colour, hover) · `--dur-base .26s` (lift, pop) · `--dur-slow .5s` (entrances); `--ease-out` by default.
- **Font:** `--font-sans`, which is Plus Jakarta Sans for Latin text with IBM Plex Sans Arabic as the fallback for Arabic glyphs.

Stylesheet roles: `theme.css` holds tokens only · `main.css` holds base layout · `premium.css` holds the shared finish (type, depth, motion, utilities).
Page-specific styles go in the component's `<style scoped>`.

## 3. Typography & spacing

- Page title (provided by `AdminShell`): 20px / 750. Section heading: 16–17px / 800. Card title: 14px / 700.
  Body: 14.5px. Meta and hints: 12–12.5px in `--muted`.
- Arabic text uses letter-spacing 0 and line-height 1.8. Both are already global, so don't override them.
- Numbers in KPIs and tables use `font-variant-numeric: tabular-nums`.
- Spacing steps: 4 · 8 · 12 · 16 · 20 · 24 · 28 · 36px. Gaps between cards are 16px, and cards have 17–22px of padding.

## 4. Components & patterns

- **Admin pages** always render inside `AdminShell` with `title` and `subtitle` props. Don't build another shell.
- **Page heading:** one compact row (the title and the status pills), 12px above the page. The chevron beside the title folds it
  away on every page and is remembered with the menu (`aiwarehouse_nav` cookie, so the server renders it folded). The title then
  sits in the top bar, inside the button that opens it again; where there is no room only its chevron shows. A page always has
  exactly one `<h1>` (with the top bar folded too, it is there for screen readers only).
- **Top bar:** see-through: `--topbar-bg` (the page's colour at 62%) with a blur, no line and no shadow. At the top of a page it
  has no surface of its own; what scrolls under it shows through. The title and e-mail keep 4.5:1 even over a black or white
  photo, and a halo of the page's colour helps the small grey text.
  The arrow on its lower edge folds it away on every page (same cookie); folded, only the arrow is left, hanging from the top of
  the page, with a dot while there are unread notifications. One row above 680px, and nothing over anything: the breadcrumb
  takes the room that is left and hides when it does not fit; the theme's name and "Sound on" become icons at 1440px and below.
- **Buttons:**
  - Primary: accent fill, 36–40px tall, `--radius-sm`.
  - Secondary: `--panel` background with a `--line` border.
  - Destructive: `--danger`.
  - Every icon-only button needs `aria-label` and `title`.
- **Cards:** `--panel` background, a 1px `--line` border, `--radius-lg` and `--shadow-sm`. Interactive cards lift by 3px on hover.
- **Pills and badges:** 99px radius, 12.5px / 800 text, a soft status background with the status text colour.
- **States:** every async view has a loading state, an empty state with a hint, and an error state (`role="alert"` with a retry button).
- **Forms:** label above the field, inputs 40px tall, focus ring `0 0 0 4px` accent at 18%. Errors appear under the field in `--danger`.
  - A wrong field turns red: border, a light `--danger-soft` tint, red label and a red focus ring. The first wrong field gets the focus and scrolls into view.
  - **Every form uses `useFieldErrors`** (Add product, the import preview and a new accounting template have their own, with the same look): `rules` says what
    is wrong with each value, `v-bind="errors.field('email')"` marks the input and `<FieldError :errors="errors" name="email" />` writes it under it. A wrong value is said
    when the field is left, everything wrong on save, and it goes by itself once the value is right. A field left empty is only said on save.
  - The form has `novalidate` (the browser's own bubbles are in its language, not the page's), and the save button is never greyed out because a field
    is empty or wrong: pressing it says what is missing.
  - An input without a border of its own puts `data-field-box` on the box around it: the box turns red.
  - Server errors go under the input they are about (the API's `invalid_field` code, its `field` and `reason`, or the 422 `loc`). Anything else goes in the alert at the bottom.
  - A server error clears when its input changes.
  - A dialog whose fields are all valid closes at once and saves in the background, with a "Saving …" pill on the page. If the save fails, the dialog opens again with the data and the errors.
  - A step that depends on earlier fields (such as **Add variant**) is locked (`aria-disabled`) until they are complete. Clicking it says what is missing.
- **Send to website** (Add product only, never Edit): an outline button in the dialog header, beside the close button (the footer keeps only **Discard draft** and **Add product**).
  - It is off (`disabled`, with the reason as its tooltip) until the product has at least one variant and nothing in the form is wrong,
    now or from the server (`canSendToWebsite` in `stores/productDraft.ts`).
  - It saves the product exactly like **Add product** (dialog closes at once, saved in the background); the page then calls
    `POST /api/v1/products/{id}/send-to-website`, which stores a `product.sent_to_website` notification for every active Admin/Dev
    (the bell in `AdminShell`). That endpoint is where a real website publish call goes once one exists.
- **Products page groups** (`pages/admin/products.vue`): a product's variants stay together. `grouped=true` of `GET /api/v1/admin/variants` makes
  `limit`, `offset` and `total` count products, so a page never cuts one.
  - Two variants or more hang under a heading: a stack of up to three of their photos (it fans out under the pointer), how many there are and
    their colours, the price range of those in stock, the units, and a green / amber / red bar of how many are available. A single variant is one plain row.
  - The variants are beads in their own colour on a thread from the heading to the last one (on cards the thread is the starting edge).
  - The heading (or its button, `aria-expanded`) folds them; **Fold variants / Show variants** does it for every product and is auto-saved. Its box ticks them all.
  - A product stands where the first of its variants would in the sorting; its variants follow the same order, or the order they were added in for "#".
- **Products page columns** (the owner's catalogue sheet): م / #, الصورة, اسم المنتج, الباركود, النوع / التصنيف (with the subcategory
  under it), السعر, الكمية المتاحة, التوفر, حالة المخزون. A real `<table>` while the list is 900px wide or more, cards below that
  (a container query, so folding the menu counts).
  - Every heading sorts the **whole list** on the server (`sort` and `order` of `GET /api/v1/admin/variants`, `SORTS` in
    `services/variants.py`), not only the page on the screen; the same heading again turns the order around, `aria-sort` and the
    arrow say which. Ties stay newest first. "#" is the order they were added in (newest first, the default); "Photo" puts the
    variants without one first. Cards have a sort list and a direction button instead. The sorting is auto-saved with the search.
  - **Quantity** is what can go out now: the units no merchant holds ("8 held by merchants" is added when some are).
    **Availability** follows it (Available, Limited quantity, Unavailable). **Stock status** follows every unit in stock (In stock,
    Low stock, Out of stock). "Limited" and "low" mean `LOW_STOCK_QUANTITY` units or fewer (default 5, 0 turns them off). The
    product's status set by hand in Edit product is not used here: it does not follow the stock.
- **Details window** (`LedgerDetailModal.vue`: Products, Received from merchants, Withdrawals): photo, label/value facts and every
  merchant's SKU as a label (not for read-only accounts). A value starts on the side its label does, whatever its own direction:
  text goes in a `<bdi>`, never `dir` on the box. "Before → after" uses `arrow` from `useAppPreferences()`: ← in Arabic.
- **Reports & tools** (التقارير والأدوات, `ReportsToolsMenu.vue`, on the **Products** page, Admin/Dev only): variants are
  ticked on their rows (a box at the start of each row, which does not open the row's details; the one in the header ticks
  every variant on the page, a dash when some are ticked; **Select all** in the toolbar ticks every variant of the current
  search on every page, and the same button then reads **Deselect all**), of any products; the selection stays while searching
  and paging ("3 selected" with ✕ to clear it). The menu sits beside the search.
  **Delete** (red, with the number ticked) appears beside it once something is ticked. The API has no variant delete, so it
  deletes each ticked variant's whole product, once, with all of its variants. It always asks first (`ConfirmDialog`: Cancel is
  focused, Escape or a click outside deletes nothing), stops at the first failure and ends with the 5-second toast. Other roles get neither
  box nor menu; read-only accounts also do not get the merchants' codes. The menu holds:
  - **Send to website** (ابعت للموقع): every ticked variant, with its product (`POST /api/v1/products/send-to-website`
    `{variant_ids}`). Like Add product's Send to website, it notifies every active Admin and Dev, once for the whole
    batch (`products.sent_to_website`; one product: `product.sent_to_website`), and the toast says how many were sent.
  - **Prepare to stock-out** (تحرير الطلبية للصرف, `StockOutOrderDialog.vue`): the ticked variants with units available, each
    waiting for its quantity (1 to what is available), saved with ✓ or Enter into a label with edit and remove buttons (like
    the merchant codes); several products: each variant names its product. Ticked variants with no stock are left out (said).
    - Prices come from `POST /api/v1/stock-out-orders/plan`: each variant's oldest stock row first (`created_at`), at that
      row's price; when it is not enough the rest comes from the next row, and the dialog lists each part ("3 at 100, then
      2 at 120"). Units older than the stock rows are priced at the variant's price ("earlier stock").
    - **Export** (PDF / Excel, in the page's language) lists #, photo, product, variant (colour · style · size), its barcode (CODE-128, with the number under it), merchant SKU
      (the chosen merchant's, else the first), SKUs (every merchant's code for the variant, one under the other: "• 12314564654 - Amazon", left
      to right in both languages, "—" when it has none), quantity and received-on, and the total quantity: **no prices** (it is for
      packing). Named after the product, or "Stock-out order 2026-12-19" when the variants come from several. The photo is
      a small-medium thumbnail (13 mm in the PDF, 56 px in Excel) on a variant's first row only.
    - **Stock out** (to the merchant chosen in "Stock out to"): every product in one transaction (products locked in id
      order), one withdrawal per stock row at its price, all or nothing; the selection is then cleared.
    - The per-product addresses (`/api/v1/products/{id}/stock-out-order…`) remain for older clients.
  - **Download barcodes** (`POST /api/v1/barcode-labels`, `services/barcode_labels.py`): an A4 PDF, five strips a page, one per
    ticked variant, cut along dashed lines: on the **left** the variant's CODE-128 barcode, large (28 mm tall, bars 0.33–0.9 mm;
    a long external code gets thinner bars rather than crossing the cut line,
    pure black: it scans when printed and stuck on the product) with the product and variant under it; on the **right** the
    variant's main photo (42 mm), only to tell the labels apart while cutting. The same layout in both languages (a physical
    label). A variant from before every variant had a barcode is given one.
- **Style, size, FN SKU**: each variant has an optional **style** (الشكل) and **size** (المقاس), on one row beside the colour in
  Add / Edit product (`product_props.style` / `size`), and an optional **FN SKU** (Amazon's fulfilment code), asked for only
  when one of the variant's merchant codes is an Amazon merchant (by name or address name; also shown while it already has
  one, so it can be cleared); the product has its own optional FN SKU (Product tab, `products.fn_sku`, always shown). Spaces are tidied; empty clears it on Edit. Shown on
  the variant cards ("Style Slim", "Size XL", "FN SKU …") and under the product's title. A colour alone no longer tells
  variants apart, so every page names a variant **"Colour · Style · Size"** (`utils/variantLabel.ts`): Stock In, Stock out,
  their search results, Products, Received from merchants, Withdrawals (their info windows list Style and Size apart),
  orders and labels; the variants, receipts and withdrawals lists return `style` / `size`. A restock copy
  (`/props/copy`) keeps the variant's style, size, FN SKU and "Set of". Migration `20261219_0028`.
- **Folded descriptions**: in a product's details the product description is folded under its header (like the variants)
  and opened with a click.
- **Field groups in Add / Edit product** (`FoldSection.vue`: a header button with a line saying what the group holds, the
  body in `<CollapseTransition>`): Product tab: [titles, brand, category, FN SKU], [optional product details], [dimensions], [features & attributes] and [Arabic and English descriptions];
  each variant: [price, quantity, set of], [colour, style, size] and [Arabic and English descriptions], whose line says
  "Same as the product's description" or starts the variant's own text. The optional groups and variant descriptions start collapsed.
  Any group with a field error opens automatically, and stays open while the field is fixed. Status and photos stay outside the groups.
- **Description text** is regular weight and small enough to read as body text: 14 px (Arabic 15 px, line height 1.9) in the
  catalogue and the edit window, 13 px in tables (Withdrawals, Received from merchants, Stock In / out).
- **Category** (Add / Edit product, required): a table of its own, `categories` (one row for a name, whatever its capitals). Products and
  subcategories keep its **`category_id`**; the database refuses a subcategory of another category (`fk_products_subcategory`).
  - The form **searches by the name and saves the id** (`useProductDetails`, `categoryPayload`). A new name is added from the list
    ("… is new. Add it as a category"), or by the API when it is only typed; every new category starts with a General subcategory.
  - The API still answers with the name (`category`) beside `category_id`, and takes either (a store import only knows the name).
  - "Other" (أخرى) has the same id in every database: the category of a product saved without one. Migration `20261228_0037`.
- **Product Details** is optional on Add and Edit. Search by name or create a manufacturer. Subcategory appears directly after Category once a category is entered.
  The product stores their UUIDs. Changing category clears the subcategory. Each category has a General option
  that remains unselected by default. Finish Type is free text. Country of Origin searches English and Arabic names
  and ISO codes, with local flags. The database stores the two-letter ISO code. Migration `20261223_0032`.
- **Dimensions** is the third collapsible group. Both tabs accept optional length, width, height and weight.
  Each positive measurement needs a unit. Length units are shared across all three axes and both tabs.
  Weight has its own list. Custom units become reusable when the product saves. Clearing a value clears its unit.
  The API accepts each pair together, for example `product_length` and `product_length_unit`, with up to
  12 integer and 6 fractional digits. Packaging also accepts a positive whole carton count, a packaging type
  and a nullable fragile flag. Leaving the flag empty means unknown. Shape and Material are optional per variant.
  Run `alembic upgrade head` in the backend before deploying this release (revision `20261224_0033`).
- **Features & Attributes** is the fourth collapsible group (المميزات والخصائص), all of it optional, in two tabs that each say how many
  of their fields are filled (`GroupTabs.vue`, the tabs of Dimensions too: arrows, Home and End; a tab with an error is red and opens).
  - **Features** (`ProductFeatures.vue`): Recommended Use for the Product, Special Features, Included Components and Care Instructions,
    texts of up to 100 characters whose count ("24/100") shows while they are written; and Assembly Required: **yes** is green
    (`--success`), **no** is black (`--ink`), and "Clear" takes the answer back (null: nobody said).
  - **Attributes** (`ProductAttributes.vue`): any number. **Add product attribute** (ضيف خاصية للمنتج) opens one long box with a separator a little
    before its middle, "Name" over the first side and "Value" over the second (in Arabic the name is on the right). The name suggests
    the attributes other products have; a new one can be typed. The value is off until there is a name, and the box grows with it.
  - **✓** (or Enter) keeps the box in the draft, read-only, with a pen and a bin; ✕ (or Escape) gives up what is being typed. Both
    sides are filled or neither, and an attribute is there once: after ✓ or Save the side that is wrong is red, its label over it and
    the reason under it. Save takes a box with both sides without its ✓, and leaves out an empty one.
  - Nothing reaches the server before Save. The product stores each attribute's **id** (`product_attributes`: id, value, place in the list);
    a name typed for the first time joins the shared list (`attributes`, one spelling whatever the letter case) in that same save.
  - On a phone the open box takes the whole row, with its buttons under it. A product's details list what is filled. Rules:
    `utils/features.ts`. Migration `20261227_0036`.
- **Set of** (each variant, optional): how many pieces one unit holds ("Set of 6"), next to the quantity on Add and Edit
  product. Empty, or a whole number above zero (`product_props.set_of`, checked by the database too); clearing it on Edit
  removes it. A new variant copies it from the previous one, like the price and quantity.
- **Product photo** (Add / Edit product): the product has no photos or videos of its own. Its photo (the avatar in lists,
  Stock In / Stock out, image search) is the **first photo of its first created variant**, however many photos that variant
  has (`media.sync_product_cover` keeps one `product_images` row on that same file; `cover_url` in the API). Removing that
  photo moves the product's photo to the variant's next one. A store import puts the store's product photos and videos on
  its first variant, after the variant's own, each once. Older products whose variants have no photo keep their own photo.
- **AI-generated photos and videos** belong to variants (`product_media.is_generated`; `generated_photos` /
  `generated_videos` of each variant), shown under "Made by AI" in the variant's card, never as its cover or the product's
  photo. The AI images that older products had are on their first variant (revision 20261215_0026).
- **Product inventory** shows one view at a time, without tabs: the products, or the one opened from them. Choosing a row fades
  the list out, then the product in. **← Products**, first in the bar at the top of the product, goes back to the same spot in
  the list, on the product that was open. The list keeps its search and filter; a product opened again keeps its variant
  filters, and a different one starts without any. A save leaves the open product as it is being read (its variants, one of
  them, or its details), and never takes the person out of what they opened while it was being saved.
  Search variants by colour, size, merchant, SKU or barcode, filter by stock, or sort by quantity. Open a variant
  for allocations, media and barcodes. The separate Products page still handles bulk actions.
  - **One scroll:** the page scrolls, never a pane inside it. The product's bar (← Products, Edit and Delete; from an opened
    variant ← Products, ← Product variants and the product's name) sticks under the top bar, whose height (0 when folded) `AdminShell`
    publishes as `--admin-topbar-h`. A product and a new page of products start at their top.
  - **Spacing:** 4 · 8 · 12 · 16 · 24 · 32px (`--space-1…6`), panes padded 16–24px (`--pad`). Toolbar fields and buttons are
    44px tall (40px inside a pane) with an 11px radius. Product rows: 48px photo, the name on two lines at most, brand ·
    category and SKU on one line; the figures end-aligned in their columns. Below 760px each product is a card with its
    three figures labelled. The product's three totals are equal columns (two, then one, below 550px).
  - **Colours at a glance:** the Variants column shows the count and one dot per colour (the first six, then "+N"); a
    colour sold out in every variant is a hollow dot.
  - **Mixed scripts:** variant titles and brand · category are joined by `<Joined>` in `ProductCatalogList.vue`. Each part is
    isolated (`<bdi>`), so «بيج · Foldable · S» reads in the page's order in English and Arabic.
  - **A variant's sheet:** its blocks (each with its rule) flow into up to three columns of at least 300px, top to bottom,
    then across; on a phone they form one column.
- **Negative numbers**: only a Stock In's unit price may be negative (a credit from the merchant); every other price and
  every quantity stays 0 or more. A credit lowers the variant's stock value and average price like any stock row.
- **Add product tabs** (`ProductInventoryModal.vue`): **Product**, one tab per variant (its photo or colour and its number) and **Add
  variant** sit in rows of up to 7 (4 on a phone); more go to a new row below, and past three rows the strip scrolls. Below 900px
  Product and Add variant take two places each, so their words and icons fit. Each tab has a
  soft shadow (stronger and tinted when active or missing something) and room around it, so its whole border shows; a variant with
  something missing gets a small warning badge on its corner. A variant not saved yet has a small round delete icon (×) on its
  top-left corner in both languages (the warning badge moves to the top-right) ("Remove variant 3" / "امسح النوع 3"): it asks first ("Remove variant 3": everything typed in it will be lost),
  and the tab that was open stays open. Saved variants have no delete icon (the API has no variant delete).
- **Add variant locked**: it opens once the product and every variant are complete. A variant left incomplete on another tab
  (an import, a restored draft) always shows its warning badge, and the lock says which one and what it needs: "النوع 3 لسه
  ناقصه: اللون. كمّله الأول قبل ما تضيف نوع تاني." (plus how many others are incomplete). Pressing it opens that variant
  with its fields marked.
- **Delete product** (Product inventory, Admin/Dev): a small red trash icon at the end of each product's row, before the expand arrow
  (icon only: the tooltip and the screen-reader name say "Delete: <product>"). It asks first (`ConfirmDialog`). The details panel
  keeps only **Edit** and no longer shows an "Available for sale" label (the row's stock pill already says it).
- **Import from link** (Product inventory, Admin/Dev): a button beside **Add product** opens `ProductImportDialog.vue`.
  - The user pastes an Amazon Egypt, Noon or Jumia Egypt product link. The store chip lights up as the link is typed; any
    other link is refused in the browser. The API (`POST /api/v1/product-import`) reads the product, every variant
    (colour, price, quantity, SKU), the Arabic and English titles and descriptions, photos and MP4 videos.
  - **Category**: the store's breadcrumb, its most specific step ("Home › … › Ornament Hooks" → "Ornament Hooks"; never
    "Home" or the product itself). It fills Category; a category that exists in other letter case keeps its spelling.
  - **Every photo of every variant, and only its own**: each variant's own page gallery (Amazon: one page per variant,
    e.g. 6 photos each), up to 20 per variant. The store's product gallery is the linked page's colour, so it is never
    added to another tab (it used to go to the first tab: a Brown link put Brown photos on the Black tab). A variant
    whose page failed takes the photos of a variant of its colour (another size), or the product's when they are its
    colour (one variant, no colours, the linked colour); otherwise it stays empty and is flagged for photos.
  - **Variant order**: Amazon's variant data lists variants in no set order; tabs follow the swatches as the page shows
    them (`data-asin` / `data-defaultasin` order, else `variationValues`), so the first swatch is tab 1.
  - **Each photo once**: a store lists one photo under an address per size (Amazon's "hiRes" `…/I/71abc._AC_SL1500_.jpg`
    and "large" `…/I/71abc._AC_.jpg`; Jumia's `fit-in/300x300` and `680x680`). Photos are compared by the store's photo
    (`photo_key`: Amazon's image id, Jumia's product path, else the address without its query), kept where they first
    appear, at their largest size (the browser applies the same key, `photoKey`).
  - **Same picture, other address**: Amazon often lists a photo's big copy and its smaller one under *different* image ids,
    so addresses (and file checksums: the bytes differ by size) cannot tell. Once downloaded, each variant's photos (and
    the product gallery on its own) are compared by picture — shape, a 64-bit dHash, a 16×16 colour copy (at
    most 5 of 255 apart per colour; the distance runs in the Cython kernel `picture_distance`). Copies become the
    biggest copy, once, in the first place. Colour counts, and variants are never compared with each other, so a black
    and a brown pair of leggings in the same pose stay two photos. The import waits up to 25 s for its photos (they are
    then ready for Add product); a photo not downloaded by then is kept as it is.
  - Speed: the long scans of store pages (where a JSON blob ends, photo addresses without repeats) run in a Cython kernel
    (`app/speedups/store_pages`); saved photos are re-encoded 4 at a time in worker threads.
  - Nothing waits for something it does not need: the Arabic page loads with the English one and then alongside the
    variants' pages (6 at a time); colour swatches are worked out for every colour at once. As the import answers, every
    photo starts downloading on the server (12 at a time, over kept-open connections to the image hosts) and the browser's
    requests (6 at a time) collect those downloads instead of starting new ones; the swatches share them too. Downloaded
    photos are kept 5 minutes (at most 200 MB) and Pillow checks run outside the event loop
    (`MediaPool` in `backend/app/services/product_import/__init__.py`, closed on shutdown).
  - Quantity, as each store shows it: **Amazon** "Only 1 left in stock" (else, when it only says "In Stock", the largest
    choice of its Quantity list); **Noon** the stock of the seller's offer the link points at (`?o=`), "Only 1 left in
    stock"; **Jumia** "4 units left" (an icon inside the line is ignored) or the variant's stock. "Out of stock" / not
    buyable is 0; a store that shows no number leaves the quantity empty for the user.
  - Photos and videos are downloaded through `GET /api/v1/product-import/media` (the stores' media hosts only), else straight
    from the store's image host when it allows that, with a "{done} of {total}" progress bar. One that fails is skipped and
    counted in the dialog's note.
  - **Import from your browser** (`utils/browserImport.ts`): when a store refuses the server (a robot check or no answer, common
    for cloud servers), the dialog opens a two-step section: drag the **Send to AI Warehouse** bookmark to the bookmarks bar
    once, then **Open the product page** and click the bookmark there. The person's browser fetches the store pages the API
    asks for (`POST /api/v1/product-import/pages`, rounds until the product is read) and the same readers run on them.
    - The bookmark fetches only the store's own product pages, first without the person's store cookies (with them only for
      a page that was refused), and talks only to AI Warehouse; the app listens only to the three stores' https sites.
    - A store page that AI Warehouse did not open opens AI Warehouse itself (`?import=browser`); another admin page goes to
      Product inventory (`plugins/browser-import.client.ts`). A small status box on the store page says what is happening.
    - Nothing is bypassed: if the store asks the person to confirm they are a person, they do it on the store page.
  - Then **Add product** opens filled in (`productDraft.loadImported`). Nothing is saved until the user presses **Add product** or
    **Send to website**. A note at the top names the store, links to the page, and lists what the page did not show. Those
    fields are already marked as errors, so the user sees what is left.
  - A field the store does not show stays empty, never guessed: no price, no quantity, no Arabic text. The swatch comes from the
    colour name, else from the colour's photo. A variant without a store SKU gets one (`AMZ-…`, `NOON-…`, `JUM-…`).
- **Add store** (the import dialog's second choice, `StoreImportForm.vue`; Admin/Dev): one or more store pages (Amazon: a
  seller's results, `amazon.eg/s?me=…`; Noon: a store or category, `noon.com/egypt-en/p-…/`), each with its own **dealer** and **Auto-confirm** switch.
  The marketplace supplies the initial dealer unless the form opened from a dealer page. Manual edits stay local to that row.
  Each link gets its own preview. The numbered links switch between previews in the same submission. The first choice, **Add product**, is unchanged.
  - Read in the background (`store_imports.run`, `services/store_import/runner.py`): the store pages first (at most 40 pages,
    500 products), then each product with all its variants, by the same readers as Add product. Two colours listed apart
    are read once. A product that cannot be read is **skipped** with its reason (Read it again on the preview); the
    import goes on. Its photos are downloaded and kept with the import (`media/store-imports/<id>/`).
  - Speed: the store pages are read one after another (each gives the next); then **4 products at a time** from our
    server (`PRODUCTS_AT_ONCE`), applied in the store's order (the same result as one by one). Through the person's
    browser, **3 lanes** (`BROWSER_LANES`): each lane claims its own product (`state.claims`, lapsing after 3 minutes)
    and gets the next product's needs in the answer that ends one; a lane with nothing left is told to wait.
  - Reading a page: `by_id` / `by_class` try only the tags around the id or class name, found in a lower-cased copy of
    the page (made once per page), else by the compiled `find_ci` (`app/speedups/store_pages`). Same element as the
    plain search (a fuzz test checks it). A real 1.1 MB Amazon page: about 90 ms of reading before, about 11 ms now.
    The rest of the time is the store answering.
  - Never stuck: the reader holds a **lease** in `state` and renews it every 20 s. While no reader has started, the preview
    says **Starting the import…**. If no reader holds the import (the worker is stopped, is an old one that does not
    know the job, is busy, or died), the preview's next look at it (`GET …/store-imports/{id}`) starts it in the API, from
    where it stopped. A worker's run stops after 10 minutes and queues the rest (the worker kills a job at 15).
  - The store refuses our server: the import goes on **through the person's browser** with the same bookmark (it now reads
    store pages too, so it is dragged again once): **Open the store page** on the preview, click the bookmark there; each
    step asks for its pages (`POST /api/v1/store-imports/{id}/browser`). Photos our server could not download are fetched
    by the browser from the store's image host and sent (`…/photos`).
  - **Preview page** (Merchants › Dealers › dealer › Import preview, `/admin/merchants/dealers/import-products-preview/<id>`),
    opened at once and updated every 2 s while reading or saving. Tabs with counts: All, Needs attention, New, Updated,
    Unchanged, Skipped, Saved. A searchable list (a coloured edge: green ready, **yellow** a required field empty,
    **red** something wrong) beside the editor (`StoreImportEditor.vue`); on a phone one or the other, with Back to list.
    Something to fix is **red**: the message (in red) and the field's border; a wrong value is filled light red, an
    empty required field light yellow ("This field is required."). While the person changes a field it is plain; the
    check that comes back with the edit (`PATCH …/items/{item}`, saved as it is typed) makes it red again if it is still
    not right. The theme styles inputs and small text with `!important`, so these styles use `html[data-theme]` and
    `!important` too, with plain selectors (Vue's scoped styles mark the last element; a trailing `:is()` hides it).
    Products and variants can be left out; photos removed or added.
  - A variant's fields fold in two groups (`FoldSection`): **SKU, colour, style and size** and **Set of, FN SKU, price
    and quantity**. A complete group starts folded with a one-line summary; a group with something to fix is open, and
    stays open once it was. Each variant links to its own page in the store (**Open in the store**: Amazon's ASIN,
    Noon's colour page), kept with the saved variant (`product_props.source_url`) and shown on the product as
    **Store page**.
  - **A colour name is only a colour** ("White", "أبيض"), on Add product's import and on Add store alike: the variant's
    colour choice when it is a colour's name, else what the variant's page states in its details ("Colour: White":
    Amazon's overview table, technical details or detail bullets). A store's other choices are never part of it: a
    size or style choice fills **Size** / **Style**, anything else ("2" of "Number of Items", or a number a store put
    where the colour goes) is the variant's **Variant label** (`product_props.label`, optional, editable on Add / Edit
    product and the preview, and part of the variant's name everywhere: "White · 2"). Digits or symbols alone are
    never a colour name (`colors.is_colour_name`).
  - The colour name, as on Add / Edit product: the colour picker names the colour (`arabicColorName`) unless the person
    typed a name of their own (a name from the store counts as typed). A new variant with a colour but no name (the
    store showed none) is named the same way on the server (`colors.picker_name`; the two palettes are kept equal by a
    test).
  - A product AI Warehouse has (found by its SKUs, else name and brand) is **Updated**: each changed field says what it is
    now; an empty imported value never clears one. Its quantity and price change only when ticked ("Update the quantity":
    a correction; "Update the price": the units in stock are repriced). Its variants keep their photos.
  - **Confirm** (the bar at the bottom) is enabled only when nothing to save is red or yellow; each product is saved alone
    (`store_imports.save`); one that fails stays red with the reason. New products get the dealer as "merchant from" and
    its SKU on each variant. **Auto-confirm** saves what is complete (with its quantity and price changes) when reading
    ends; the rest waits on the preview.
  - Changes to one imported product wait for each other (its row is locked): photos arriving from the browser never
    overwrite an edit, and the other way round.
- **Dealers** (Merchants › Dealers, `/admin/merchants/dealers`; the Merchants menu item is a group: Merchants, Dealers):
  every dealer with its products and imports; a dealer's page has two tabs, **Products** (theirs as "merchant from", or
  with one of its SKUs; each opens in Product inventory) and **Imports** (each opens its preview), and **Add store**.
  `pages/admin/merchants.vue` is only the parent of every Merchants page (`<NuxtPage />`); the merchants list is
  `merchants/index.vue`.
- **New / Updated badges** (`ImportBadge.vue`, `useImportBadges`): a product or variant a store import created or changed,
  shown on Product inventory, Products and the dealer's page **for each person until they open the product** (its details,
  or a Products row's info window; `POST /api/v1/product-badges/{id}/seen`).
  - Each variant's SKU belongs to the store's dealer, named **Amazon**, **Noon** or **Jumia** (merchant type always `dealer`).
    It is the only thing the import itself writes.
  - Replacing an unsaved Add product draft asks first (the confirm dialog).
- **Toasts:** `useAppToast().add({ title, description, tone, duration })` (`composables/useAppToast.ts`), rendered by the single
  `<AppToaster />` in `app.vue`. Don't use Nuxt UI's `useToast()` / `<UToaster>`.
  - **Place:** the end side of the page (bottom right in English, bottom left in Arabic), full width at the bottom of a phone.
  - **Card:** frosted glass (`--panel` at 86% with blur), a soft glow of its tone from the start edge, an icon badge, the title in bold, the
    audit line under it, a close button, and a 3px line along the bottom that shrinks over the toast's life.
  - **Tones:** `success` (`--success`, the tick draws itself), `error` (`--danger`, the badge nudges once), `info` (`--accent`).
  - **Stack:** up to 5 toasts, stacked like a deck with the newest in front. Hovering or focusing the stack fans it out and pauses every timer;
    so does a hidden tab.
  - **Closing:** after 5 seconds, with the close button, with Escape (focus moves to the next toast), or by swiping it sideways. F8 focuses
    the front toast.
  - **Screen readers:** success and info toasts are `role="status"`, errors `role="alert"`, so each one is announced at once.
  - **Reduced motion:** timers run in JavaScript, so toasts still close; under reduced motion they appear and leave without moving, and the
    progress line is hidden.
  - The text is an i18n key, like every other string.
  Every save, edit, delete, stock-in, withdrawal and send-to-website ends with `useActionToast().done(kind, values)`
  (`composables/useActionToast.ts`): the title says what happened and a short audit line under it says who did it and when
  (the same actor the audit triggers store). Don't add inline success notices next to it.
- **Words a person reads** (every label, hint and error, in both languages) are plain and beginner friendly:
  - No technical words: no HTTP, API, server, database, SQL, FIFO, ID, captcha or "batch". Say "variant", "product code (SKU)",
    "number", "connection". `scripts/check-frontend-regressions.mjs` fails on these.
  - An error says what happened and what to do next ("Check your internet connection and try again").
  - Every failure from the server goes through `utils/friendlyError.ts`:
    - A server message a person can meet is translated (`SERVER_MESSAGES` → `i18n/errors.ts`).
    - Anything else gets the plain message of its kind (signed out, not allowed, not found, too big, too many tries, our side).
    - The technical text goes to the browser console only. The import dialog keeps it under a collapsed "Details for support".
  - Arabic is the app's Egyptian Arabic with correct grammar: «نوع» is masculine (نوع جديد), and «أنواع» keeps its hamza.
- **Notification panel** (`AdminShell`): the header and footer stay put and only the list (`.notification-list`) scrolls, so the panel
  never grows taller than 75% of the screen (640px at most). **Product inventory** lets its content use the full width of the
  screen (`.admin-content-wide`) and gives the product's name column most of each row.
- **Icons:** `@lucide/vue` only, at 14–18px. Use `class="rtl-flip"` on icons that point a direction (see §5).
- **Photos in search:** whatever a search finds shows its photo when it has one. Lists of products and variants have their thumbnail; a
  suggestion (`EntityAutocomplete`, `ProductLookup`) takes a `photo`, shown beside its name and in the field once chosen (`OptionPhoto`). Once one
  item has a photo the others get a picture sign, so the names stay in line. The main search bars that find products (Products, Product
  inventory, Stock in, Stock out, Received from merchants, Withdrawals, a dealer's products) have a small list under them while
  someone types (`SearchSuggest`): the first six products the page itself found (it asks for nothing more), each with its photo, name and a
  short detail. Choosing one searches for it (`fill`), and opens it on Stock in and Stock out; in Product inventory and a dealer's products it
  opens the product. Arrows and Enter choose, Escape or leaving closes it, and a remembered search never opens it. So the page's own search
  must find a product by the name the list shows, Arabic names too. A category's, subcategory's or manufacturer's is its newest product's.
- **Shared building blocks:** `EntityAutocomplete` (its list closes when the input is left; an `id` or `aria-invalid` given to it goes on
  the input), `GroupTabs` (tabs inside a field group), `useRowFocus` (lists whose rows open and close in place), `HoverBarChart` (bar charts), `LazyDonutChart`, `AnimatedNumber` (KPI values),
  `v-reveal` (`utils/reveal.ts`), `ProductCatalogList` (the read-only catalogue; pages add actions through its slots).
  Reuse them before writing new ones.
- **Auto-save:** every form, filter and composer keeps what the user typed across a refresh with `useAutosave(key, source, restore)`
  (`composables/useAutosave.ts`). Drafts live in IndexedDB on the device, per user, photos included; nothing reaches the API before
  submit. Clear the draft after a successful submit (`draft.clear()`); sign-out deletes the user's drafts. Never auto-save passwords.
- **State:** shared client state lives in **Pinia** stores (`app/stores/`: `productDraft`, `merchants`, `inventory`),
  built with `reactive`/`ref`; rules stay in pure modules (`utils/inventoryDraft.ts`) so they can be unit-tested.
  App-wide session state uses Nuxt **`useState`** (`useCurrentUser()`: one shared signed-in user, cleared on sign-out).
  Local form objects use `reactive`.
- **Stock rows:** every stock-in (opening stock, each Add stock) is a stock row with what is left of it.
  - Stock Out withdraws from one row. Other decreases (sales, negative corrections) take from the oldest rows first.
  - Stock In and Stock Out list only rows that still hold units. Received from merchants keeps every row.
  - Stock In / Stock out list the variants as rows; a variant's stock rows are **not** listed under it. A click on the variant
    opens its **stocks pop-up** (`VariantStocksModal.vue`): the variant's numbers on top, then a **tab per stock** that
    still holds units (every one, wrapping onto more lines; "#n · date · units left"), Stock In newest first, Stock out oldest
    first (the order they are used up), arrow keys / Home / End move between tabs (mirrored in Arabic). Below the tabs the
    chosen stock: type, received at / by, merchant and code, quantity, left, unit price, total, note. Stock out: "Withdraw
    from this stock" opens the withdraw form on top; Stock In: "Add stock" in the footer. After either, the pop-up reloads
    (the new stock is chosen; an emptied one leaves). The variant's other details fold under "Variant details". A Stock out
    variant with no stock rows (older stock) is withdrawn as a whole from its pop-up.
  - Adding stock and withdrawing happen **only inside the pop-up**: variant rows and the stock search results have no
    button. A found stock opens its variant's pop-up on that stock's tab.
  - Each product is its own card, with a 10 px gap between them; the open product is lifted: a soft shadow, a 3 px light
    accent ring and an accent border (`.so-product.open`, `stock-browser.css`).
- **Accounting sheet** (`AccountingSheet.vue`) looks like a spreadsheet: grey column letters and row numbers, a cell-reference bar, and an accent outline on the selected cell.
  - Bad cells get a red tint and a red corner mark; a cell whose column was missing from the file is hatched.
  - Keys: arrows (mirrored in Arabic), Tab, Enter or F2 to edit, Escape to cancel, Delete to clear.
- **Accounting result** (`CalcPanel.vue`) replaces a monthly sheet, so it reads like one: sales − fees = net sales − commission −
  tax − purchase = profit along one line (a receipt down the page on a phone), then a row per product in the same order.
  - The months are pills at the top, like the tabs of a workbook. The numbers on the page stay until the new ones are there (dimmed).
  - `PurchasePriceField.vue` is the only thing typed there: Enter and leaving the field save, Enter goes to the next one, a click
    selects the price, Escape gives it up. Its arrow, or an emptied field, goes back to the Stock In price. What went wrong is said
    under the field. Orange means "probably not what you paid".
  - Profit is green, a loss red; nothing else is coloured. The theme greys every `td`, `small` and `p` of the admin pages
    (`main.css`), so the colour sits on the element inside them (`td > bdi`).
  - A table above 1240px; below it a card per product with as many amounts side by side as fit, so the profit is never off the screen.
  - What needs a look stands above the table with its remedy in it: link the SKUs, type the prices, add the missing fees column.
- **Picking from a list** (`ColumnPickerModal.vue`): every row is one big target with its examples; the useful ones are ticked, and
  the button says how many. Linking (`LinkSkuModal.vue`) goes one at a time, the likeliest first, and always offers Undo.
- **Long windows** (`.ac-modal`): the title and the buttons stay in view, the rest scrolls.
- **Long lists inside a card** use `MiniPager`: a product's variants (5 a page), from `useStockRows()`.
- **Two languages per product:** Add/Edit product asks for an English and an Arabic title, and an Arabic and an English
  description for the product and for each variant (Arabic inputs are `dir="rtl"`, English `dir="ltr"`). The brand is optional.
  Typing a product description copies it, as it is typed, to the variants that still show the product's text in that language;
  a variant edited on its own keeps its text, and variant edits never go back to the product.
  The dialog is wide (up to 1200px; full width on a phone): the two titles share one row and the Arabic and English
  descriptions (product and variant) share one row, `.inv-pair`; below 600px they stack.
- **Description bullets** (Add/Edit product, the product's two descriptions only; `DescriptionBullets.vue`, rules in
  `utils/bullets.ts`): under each description, its own optional `<ol>` and a small **Add a bullet** / **اضف نقطة** button.
  - The button opens a rounded input at the end of the list. **✓** (or Enter) makes the bullet read-only in its place, like a merchant
    SKU: its number, its text, then a pen, its ✓ and ✕. The **pen** opens the same bullet again in its place. ✕ (or Escape) leaves an input as it
    was; on a read-only bullet ✕ removes it (the second click of a double click never removes a second one).
  - Any number of them (the API stops at 200 per language, 1,000 characters each). "Add a bullet" confirms the input still open, and so
    does saving: what was typed is never lost, not even by a refresh.
  - The Arabic list reads right to left and the English one left to right in both interfaces, so each sits under its description. Two
    short bullets share a row, a long one takes the whole row, and an input grows with its text; the window keeps the open one whole
    in view with the button under it. Targets are 28px, 36px on touch screens.
  - A product's details (Product inventory) and the assistant's product card show each list, numbered, after its description.
- **One product per name + brand:** a product can't be added twice (case, spacing and Arabic letter forms ignored).
  The English title is the name; no brand matches products without one.
  The form warns early and offers the existing product; the API enforces it (409 `duplicate_product`).
- **Colour names:** a variant colour is chosen with the colour picker first; that fills in its Arabic name from
  `utils/arabicColors.ts` (aligned with the backend colour vocabulary, so chat commands find it). The name input stays disabled
  until a colour is picked, then the user can edit it; a typed name is kept when another colour is picked, and it is saved with
  the variant. A custom name may not match the chat vocabulary.
- **Photos and videos:** the product and every variant take many photos (required: at least one; the first is the main/cover photo)
  and many videos (optional), in `MediaPicker.vue` behind a small **Photos | Videos** switcher; both kinds are saved together.
  Photos are JPG/PNG/WebP up to 15 MB (20 per owner); videos are MP4/WebM/MOV up to 100 MB (`MAX_VIDEO_MB`, 10 per owner), checked by
  their first bytes. A product is created with its photos in one request; videos follow one request each (`POST …/videos`), so a failed
  upload resumes as an edit. Every item previews before saving (photos in the lightbox, videos play in the grid) and after.
  A variant's photos and all videos are `product_media` rows; a product's photos stay in `product_images`.
- **Descriptions:** a product and each variant have two stored fields, `description_ar` and `description_en` (database columns, API
  fields and form inputs alike); there is no single `description`. Lists show the one in the interface language (the other when it is
  empty), details show both (`utils/descriptions.ts`). Editing one language leaves the other alone. The product's bullets are two ordered
  lists of texts, `bullets_ar` and `bullets_en` (migration `20261226_0035`). Only the AI pipeline and the
  moderator approval requests still carry a combined "Arabic section, English section" text; it is split into the two fields when a
  product is created from it.
- **Albums (Product inventory list):** one photo is a plain image; two or more are grouped in a small album (`MediaAlbum.vue`) that
  scrolls when there are many. A click opens it like the iPhone Photos app (a sheet growing out of the small album, items in a grid);
  a click outside, the X or Escape closes it. A photo opened from it uses the normal lightbox (paging through the album); a video
  opens in a player with the same paging. Same for a product's photos and videos and for each variant's. One video shows its first
  frame with a play button.
- **Numbers and dates are English everywhere** (Latin digits, English month names), also in the Arabic UI: `localeIntlTags` maps both
  languages to `en-US`. Format with `intlLocale.value`; never call `toLocaleString()` without a locale. Use `locale.value` (`ar`/`en`)
  for words and sorting (list "and", collation).
- **Barcodes:** every product and every variant has its own CODE-128 barcode (internal `AW…` value), created with the variant and drawn
  on first request (`GET /api/v1/products/{id}/props/{variant}/barcode.svg`). Scanning a variant barcode finds its product.
  The product inventory list shows each variant's barcode (image and code) on its variant card (`.product-batch-barcode` in `ProductCatalogList.vue`).
- **Prices come from the stock rows** (`services/stock_pricing.py`), never from a variant's own list price:
  - A variant's **price** (Products, Product inventory, Stock in/out) is the unit price of its newest stock row, `0.00` when it has none.
    On Products and Product inventory it is also `0.00` while the variant's quantity is 0.
  - **Average price** = sum(unit price × units left) ÷ sum(units left) over the stock rows (`initial` and `stock_in`, never corrections)
    that still hold units, per currency; a product's average does the same over all its variants. “—” when nothing is in stock.
  - **Total value** (a variant, a product, the dashboard's “Stock on hand now”) = sum(unit price × units left) over those same rows,
    for example 50×1 + 100×1 + 112×1 = 262.
  - A variant whose quantity is 0 shows a small **Sold out** badge (`UBadge`, class `sold-out-badge`) beside its quantity.
- **Deleting:** anything the user deletes asks first in one dialog (`ConfirmDialog.vue`, `useConfirm()`): products, saved or chosen
  photos and videos, unsaved variants, conversations, memories, accounting rows/columns/templates, and closing a call room. The object
  is deleted only after the confirm button; Cancel, Escape or a click outside only close the dialog. Never use the browser `confirm()`.

## 5. RTL (Arabic) rules

1. Use **logical properties only** in new CSS: `margin-inline-start`, `padding-inline`, `inset-inline-end`,
   `border-inline-end`, `text-align: start|end`. Don't write `left`/`right` for layout.
2. `html[dir="rtl"]` overrides are a last resort. Never combine `direction: rtl` with a manual swap
   (`row-reverse`, swapped grid columns), because the two cancel out and the layout flips back to LTR.
3. Sidebars sit on the **start** side: the left in English and the right in Arabic.
4. Directional icons (arrows, chevrons, "open" arrows) get `class="rtl-flip"`. Symmetric icons don't.
5. Charts:
   - Ranking (horizontal) bar charts are mirrored automatically by `HoverBarChart`.
   - Time axes stay left-to-right.
   - Every number shown in a chart goes through the page's formatter so its digits match the rest of the page.
6. Format numbers, dates and money with `Intl` and `intlLocale` from `useAppPreferences()`. Never call a bare `toLocaleString()`.
7. Show user content (names, descriptions, messages) with `dir="auto"` or `<bdi>`.

## 6. Motion

- Use `<AppLoader fullscreen />` during permission checks and route changes. Use `<AppLoader />` for lists and `<AppLoader compact />` inside dialogs. Only the ring rotates. Keep the logo still, give screen readers a localized status, and preserve access errors and action feedback. The assistant uses `app/spa-loading-template.html` until Vue mounts.

- Entrances: `premium-rise` (sections and cards) and `premium-pop` (menus and small items). Stagger them in 70–80ms steps.
- KPI values count up with `<AnimatedNumber :value :format>`. Blocks below the fold use `v-reveal`.
- Primary actions lift 2px on mouse hover. Navigation icons and thumbnails grow slightly while their rows stay still. Keep keyboard focus outlines, touch targets and disabled states intact.
- Dropdowns, menus and folding blocks all use **one** motion, `<CollapseTransition>` (`components/CollapseTransition.vue`): height, padding,
  margins and borders grow from (or shrink to) nothing while the block fades and drifts a few pixels; it continues from where it was if
  toggled mid-way and does nothing under reduced motion. Wrap one element with `v-if` or `v-show`. Don't write CSS animations for opening
  or closing a menu or section, and don't add per-item cascades.
- Paged lists slide in the direction of the pager (`page-next` / `page-prev` transitions; Arabic mirrors them).
- A list row that goes away leaves through a `TransitionGroup` (`stock-row`): it slides out on a warning tint and the rows below glide up.
  Row entrance animations use `backwards` fill so moves can animate.
- A number that changes in place flashes once (`.tick`). Counts tween with `<AnimatedNumber :from-zero="false">`, rounded while they move.
- A refused save gives the wrong fields a short nudge (`.nudge`, 0.34s).
- Notices leave with `notice-fade`.
- **Pointer motion** (`plugins/motion.client.ts`, `premium.css` section 10):
  - **Spotlight:** cards (dashboard metrics, KPIs, user stats, accounting templates) light up softly where the mouse is: a radial accent
    glow at `--mx` / `--my`.
  - **Ripple:** primary buttons send a ripple out from the press point and give a little (`scale: .97`) under the finger.
  - Keep both off elements that hold popovers: the spotlight isolates its card, which would trap a dropdown under the next row.
  - A small theme-colored glow follows the mouse on the same animation frame. It ignores clicks and hides on drag, keyboard input, window blur and pointer exit. Touch, forced colors and reduced motion or transparency suppress the glow.
- **Theme change:** the new theme opens as a circle from the option that was clicked (View Transitions, 650ms). A new language cross-fades,
  so the flip between right-to-left and left-to-right doesn't jump. Browsers without view transitions simply switch.
- **Side menu:** when a page opens, the active item's highlight glides in from the item of the page you came from (`.gliding`, 0.5s).
- The catalogue, merchant rows, accounting templates and user rows arrive in the same light cascade as the other lists.
- `prefers-reduced-motion` must turn every animation off. The global rule in `premium.css` does this, so don't
  bypass it with JavaScript timers that animate visible layout. JavaScript-driven motion (view transitions, the menu glide, pointer
  effects) checks `matchMedia('(prefers-reduced-motion: reduce)')` itself.

## 7. Permissions in the UI

- Role rules for navigation live in **`app/utils/access.ts`** (`canUseAssistant`, `canViewDashboard`, `canManageInventory`, `landingPathFor`).
  Use them; don't repeat role lists in components.
- **`PAGE_ACCESS`** in `access.ts` says who may open each admin page:
  - The side menu shows exactly those pages, and `AdminShell` shows anyone else the "access restricted" (or "read-only") card.
  - A page that loads its own data checks the same rule first (`canOpenPage` / `canViewDashboard` / `canUseAccounting`), so a role
    without access never sends a request the API would refuse.
- Hide what a role can't use (links, buttons, nav items) instead of showing it disabled. The API still enforces every rule.
- **Products** is a view-only list for every role; Admin/Dev can also delete from it (tick, then **Delete**, after a confirmation).
  Every other product write (add, edit, restock, stock at a merchant) lives on
  **Product inventory** (`/admin/productInventory`, Admin/Dev; the old `/admin/addInventory` address redirects here).
- Landing page: `/` redirects to `/admin/dashboard`, or to `/admin/products` for read-only roles. Read-only accounts have only that page: every other address leads there (`middleware/auth.global.ts`). The product assistant is at `/assistant`.

## 8. Text & translation

- Every visible string goes through `t('key')` with **both** `ar` and `en` entries in `app/i18n/messages.ts`.
  Keep placeholders such as `{count}` identical in both languages.
- Egyptian Arabic glossary (stay consistent):

| English | Arabic |
|---|---|
| Search | دوّر |
| Select / choose | اختار |
| Add | ضيف |
| Delete | امسح |
| Edit | عدّل |
| Save | احفظ |
| Close | اقفل |
| Download | نزّل |
| Retry | جرّب تاني |
| There is no… | مفيش… |
| Could not… | معرفناش… |
| …was created | اتعمل / اتضاف… |
| Loading… | بنحمّل… |
| Dashboard | لوحة التحكم |
| Role | الصلاحية |
| Brand | الماركة |
| Phone | الموبايل |
| Email | الإيميل |
| Only | بس |
| Room | أوضة |
| Password | كلمة السر |
| Stock in / Add stock | إدخال مخزون / ضيف مخزون |
| Stock out / Withdraw | صرف المخزون / اسحب |
| Opening stock | رصيد افتتاحي |
| Sales / net sales | المبيعات / صافي المبيعات |
| Purchase price | سعر الشراء |
| Fees / commission / tax | الرسوم / العمولة / الضريبة |
| Profit / loss | الربح / الخسارة |
| Link (a SKU to a product) | اربط |
| Sort by | رتّب حسب |
| Available / limited quantity / unavailable | متوفر / كمية محدودة / غير متوفر |
| In stock / low stock / out of stock (Products page) | متوفر / كمية قليلة / نفد المخزون |

- Don't translate backend parsing keyword lists (colour, merchant and command aliases). They aren't UI text.

## 9. Definition of done for UI work

- [ ] Analyse the existing code first. Change presentation only, unless the task asks for a change in behaviour.
- [ ] `bun run build` passes (it type-checks, and 0 errors are expected).
- [ ] Checked in **Arabic (RTL) and English (LTR)**, at **1440px and 390px** wide, and in at least one dark and one light theme.
- [ ] No hard-coded colours, no physical left/right in new CSS, and no untranslated strings.
- [ ] Motion respects reduced motion. Focus is visible on everything you can click.
- [ ] Also checked at **768px** (the menu beside the page leaves about 500px). No page is wider than the screen.
- [ ] A label that may wrap (Arabic is often longer) sits in a box that grows: `min-height`, not `height`. A short action label stays on one line (`white-space: nowrap`), and its row wraps instead.

**Phones (680px and less):** the menu starts closed on every page, so the page is on the first screen. The menu button opens it.
This is a CSS rule (`.admin-shell:not(.mobile-open) .admin-nav`), so it is closed from the first paint. The desktop collapsed/expanded
choice in the cookie is not touched.
