import React from "react";
import katex from "katex";
import "katex/dist/katex.min.css";

function MathBlock({ tex }) {
  const html = katex.renderToString(tex, { displayMode: true, throwOnError: false });
  return <div style={{ overflowX: "auto", padding: "8px 0" }} dangerouslySetInnerHTML={{ __html: html }} />;
}

export default function ScientificMethodPage() {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="card" style={{ marginBottom: 0 }}>
        <h3 style={{ marginTop: 0 }}>Our Scientific Method</h3>
        <p className="muted-meta" style={{ marginTop: 0 }}>
          Our approach — <strong>Adaptive Evidence-Constrained Partial Identification (AEC-PI)</strong> — is an integrated research methodology combining established physical relationships with honest rules about when we do <em>not</em> have enough information to estimate a number.
          We do not claim to have discovered new physical laws.
        </p>

        <div className="grid-2" style={{ gap: 12, marginTop: 12 }}>
          <div className="subcard">
            <h4 style={{ marginTop: 0 }}>Why some data centers have no estimate</h4>
            <p style={{ fontSize: "0.88rem", color: "#334155", marginBottom: 0 }}>
              Most operators in India do not publish metered electricity bills, water bills, or actual cooling-tower settings for individual buildings.
              Instead of guessing a single number, our system checks what inputs are genuinely verified and clearly displays <strong>&ldquo;Insufficient input data to calculate a reliable estimate.&rdquo;</strong> when key inputs are missing.
            </p>
          </div>
          <div className="subcard">
            <h4 style={{ marginTop: 0 }}>How we classify every result</h4>
            <ul style={{ margin: 0, paddingLeft: 18, fontSize: "0.86rem", color: "#334155", display: "flex", flexDirection: "column", gap: 4 }}>
              <li><strong>Reported measurement:</strong> Published directly in an official filing.</li>
              <li><strong>Estimated range:</strong> Conditional bounds from verified compatible inputs.</li>
              <li><strong>User-selected scenario:</strong> What-if calculation you control.</li>
              <li><strong>Research only:</strong> Experimental model that did not beat simple baselines.</li>
              <li><strong>Insufficient input data:</strong> Refuses to fabricate an unsupported number.</li>
            </ul>
          </div>
        </div>
      </div>

      <div className="card" style={{ marginBottom: 0 }}>
        <h3 style={{ marginTop: 0 }}>How the Eight Models Work</h3>
        <details className="adv-details" open>
          <summary>M1 — Estimating IT Capacity from Physical Proxies</summary>
          <p className="muted-meta">Intersects independent ranges from rack counts, gross power, and building area. Refuses to estimate if proxies conflict.</p>
          <MathBlock tex={"C_{IT} \\in \\bigcap_{p \\in \\mathcal{P}} \\left[ L_p(x_p),\\, U_p(x_p) \\right]"} />
        </details>

        <details className="adv-details">
          <summary>M2 — Electricity Consumption (Conventional, Affine &amp; Time-Weighted)</summary>
          <MathBlock tex={"E_{IT} = C_{IT} \\cdot \\lambda \\cdot H, \\qquad E_{\\text{facility}} = E_{IT} \\cdot \\text{PUE}"} />
          <MathBlock tex={"P_{\\text{facility}} = C_{IT}\\left(\\alpha + \\beta \\lambda\\right), \\qquad \\text{PUE}(\\lambda) = \\beta + \\frac{\\alpha}{\\lambda}"} />
        </details>

        <details className="adv-details">
          <summary>M3 — Climate-Adjusted PUE</summary>
          <p className="muted-meta">Uses regional dry-bulb temperature, wet-bulb temperature, humidity, and atmospheric pressure. Undefined when IT electricity is zero.</p>
          <MathBlock tex={"\\text{PUE}(t) = 1 + \\alpha_{\\text{elec}}(\\lambda_t) + \\alpha_{\\text{cool}}(T_{\\text{db}},\\, f_{\\text{evap}})"} />
        </details>

        <details className="adv-details">
          <summary>M4 — Cooling Water Mass &amp; Dissolved-Solids Conservation</summary>
          <p className="muted-meta">Enforces conservation of energy, water mass, and total dissolved solids (TDS). Zero Liquid Discharge (ZLD) converts discharge to evaporation rather than eliminating water consumption.</p>
          <MathBlock tex={"W_{\\text{evap}} = \\frac{Q_{\\text{rej}} \\cdot f_{\\text{evap}} \\cdot 3600}{h_{fg}(T_{\\text{wb}})}, \\qquad W_{\\text{blowdown}} = \\frac{W_{\\text{evap}}}{\\text{CoC} - 1} - W_{\\text{drift}}"} />
          <MathBlock tex={"W_{\\text{fresh}} + W_{\\text{ext}} = W_{\\text{evap}} + W_{\\text{drift}} + W_{\\text{hum}} + W_{\\text{dom,cons}} + W_{\\text{ZLD}} + W_{\\text{disch}} + \\Delta S"} />
        </details>

        <details className="adv-details">
          <summary>M5 — Indirect Power-Plant Water Footprint</summary>
          <MathBlock tex={"W_{\\text{indirect}} = \\frac{E_{\\text{facility}}}{1 - \\ell_{\\text{T\\&D}}} \\cdot \\text{WCF}_{\\text{grid}}"} />
        </details>

        <details className="adv-details">
          <summary>M6 — Electricity Carbon Emissions (CEA v22.0 FY 2025–26)</summary>
          <p className="muted-meta">Applies mainland Indian grid emission factors (0.675 weighted avg, 0.963 simple operating margin, 0.446 build margin tCO₂/MWh). Excludes isolated island grids.</p>
          <MathBlock tex={"\\text{CO}_2 = E_{\\text{grid}} \\cdot \\text{EF}_{\\text{CEA v22.0}}"} />
        </details>

        <details className="adv-details">
          <summary>M7 &amp; M8 — Groundwater Context &amp; Future Demand Scenarios</summary>
          <p className="muted-meta">Evaluates conditional district groundwater share without assuming actual groundwater pumping, and separates planned future capacity strictly from current operating capacity.</p>
          <MathBlock tex={"\\Delta \\text{Stage}(\\%) = 100 \\cdot \\frac{W_{\\text{hyp,GW}}}{R_{\\text{extractable,district}}}"} />
        </details>
      </div>
    </div>
  );
}
