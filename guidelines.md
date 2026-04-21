**AGENTIC SHOPPING PRODUCT TITLE AND DESCRIPTION GUIDELINES**

**Purpose:** This guide provides optimization rules for product titles and descriptions designed for Large Language Model (LLM) ingestion and AI-powered catalog systems. Content should prioritize clear attribute extraction, product classification, and comparison over marketing language.

**Product Title Guidelines**  
**INCLUDE:**

* Material if it's a primary differentiator ("Merino Wool Sweater")  
* Use a consistent, structured format that includes key identifying attributes.  
* Gender (if applicable): Men's, Women's, Unisex, Kids'  
* Specific product category ("Crew Neck T-Shirt" not "Shirt")  
* Key Differentiator (if available): Technical spec that distinguishes product (30" inseam, 2.0 strength, 32oz capacity)  
* Color (if single-color product or primary variant): Use official color name

**EXCLUDE:**

* Promotional terms ("Sale", "Limited Edition", "New Arrival")  
* Subjective claims ("Best", "Premium", "Luxury", "Perfect")  
* Marketing slogans or taglines  
* ALL CAPS text (except standard abbreviations like "UV")  
* Brand name if it is a single branded customer  
* Marketing hype and subjective claims ("best seller", "premium", "elevated")  
* Repetitive phrasing and redundant information  
* Narrative sizing hypotheticals ("if you're between sizes, try..." becomes factual fit data)  
* First-person marketing voice ("our", "we believe", "you'll love")

**Character Guidelines (Recommended)**

* **Optimal length:** 50-70 characters   
* **Maximum:** 80 characters to avoid truncation  
* **Formatting:** Use title case, separate elements with hyphens or pipes

**Product Description Guidelines**

Descriptions must facilitate structured data extraction by LLMs. Prioritize factual statements over narrative. Each sentence should convey discrete, extractable information.

**Description Structure**

**Section 1: Product Classification** 

State product type, primary use case, and core function

**Section 2: Key Attributes, Specifications & Use Cases** 

List critical attributes. One attribute per sentence when possible. Short paragraphs.

Detailed technical specifications, compatibility, sizing data, and use cases. Include all legal disclosures before the 6,000 character limit.

**Agentic Storefront Limitations**

Be aware of features that may not function in agentic storefront checkouts:

* **Not supported:** Subscriptions, product bundles  
* **May not display:** Custom checkout fields, upsells, validations (Shopify Plus)  
* **App-dependent features:** Information collected via apps during checkout may be unavailable  
* **Discount codes:** May not be supported (automatic discounts are supported)

**Eligibility Requirements**  
Store-Level Requirements

* Store must be based in United States  
* Must sell to customers based in United States  
* Must be on Shopify Starter plan or higher  
* Store cannot be password-protected  
* Cannot require customer login before checkout  
* Products must be eligible for Shopify Catalog

**Product-Level Requirements**

* Must have product title  
* Must have at least one product image  
* Must have price over $0 (free products excluded)  
* Must ship to United States or Canada  
* Must be published with identifiable product URL  
* Cannot have Unlisted status  
* Cannot be hidden from search engines

**Product Title Examples** 

 Correct Format

* Men's Straight Leg Chino Pants \- 32" Inseam \- Cotton Twill \- Khaki  
* Women's Running Shoes \- Size 8.5 \- Breathable Mesh \- Black

 Incorrect Format

* "Premium Quality Water Bottle for Active Lifestyles"  
  * *Why wrong:* Vague terms, no material, no capacity, promotional narrative  
* "Jeans for Men"  
  * *Why wrong:* Too generic, fit, color, inseam

**Product Description Example:** 

 Correct Format

"Personalized ceramic Christmas ornament with red door entrance design.

Product type: flat disc ornament, tree decoration, commemorative gift.

Material: glazed ceramic with printed design, glossy finish.

Print method: sublimation printing, permanent color application.

Dimensions: 3.5 inches diameter x 0.125 inches thick.

Weight: 1.2 ounces.

Shape: circular flat disc with smooth edges.

Personalization options: family name, year, street address, custom message.

Text area: center of ornament below red door graphic.

Customization process: digital proof available upon request, production begins within 24 hours of approval.

Hanging mechanism: 6-inch red satin ribbon pre-attached through drilled hole at top.

Hole diameter: 3mm, reinforced edge to prevent cracking.

Design specifications:

\- Red door: Pantone 186C red, centered on white background.

\- Background: off-white/cream (Pantone 11-0602 TPX).

\- Text color: black (Pantone Black C).

\- Border: 0.25-inch white margin around edge.

Packaging contents:

\- 1x personalized ceramic ornament.

\- 1x organza gift bag, 4" x 5", white.

\- 1x rigid cardboard box, 4" x 4" x 1", with cushioned interior.

\- 1x care instruction card.

Durability: ceramic construction, fragile, handle with care.

Break resistance: not shatterproof, avoid dropping.

Temperature tolerance: indoor use only, \-20°F to 150°F.

Care instructions: wipe with dry microfiber cloth, avoid water immersion, store in original packaging with bubble wrap between seasons, do not microwave or dishwash.

Occasions: Christmas decoration, housewarming gift, new home commemoration, real estate closing gift, first apartment celebration.

Display locations: Christmas tree branch, ornament display stand, wreath attachment, mantel hook, window display.

Target recipient: new homeowner, first-time home buyer, apartment renter, real estate client, family establishing traditions.

Shipping: standard delivery 4-5 business days, free shipping on orders $49+, expedited options available.

Processing time: 24-48 hours from order to shipment.

Return policy: 30-day return window, full refund if defective or printing error.

Compatibility: fits standard ornament hooks, 2-3 inch tree branch diameter recommended, weight suitable for natural and artificial trees.

Alternative search terms: personalized door ornament, new home ornament, address ornament, housewarming keepsake, real estate gift, first home ornament.

Core function: commemorates home ownership milestone with customizable ceramic ornament for annual display and long-term keepsake."

**References**  
[https://help.shopify.com/en/manual/online-sales-channels/agentic-storefronts/requirements](https://help.shopify.com/en/manual/online-sales-channels/agentic-storefronts/requirements)

[https://help.shopify.com/en/manual/online-sales-channels/agentic-storefronts](https://help.shopify.com/en/manual/online-sales-channels/agentic-storefronts) 

[https://shopify.engineering/leveraging-multimodal-llms](https://shopify.engineering/leveraging-multimodal-llms) 