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
          Our method combines established physics and engineering formulas with honest rules about when we do <em>not</em> have enough information to estimate a number.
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
        <h3 style={{ marginTop: 0 }}>How Our Calculations Work</h3>
        <details className="adv-details" open>
          <summary>1. Estimating IT Capacity from Building Details</summary>
          <p className="muted-meta">Uses rack counts, total power, and building area together. If numbers do not agree, we do not guess.</p>
          <MathBlock tex={"C_{IT} \\in \\bigcap_{p \\in \\mathcal{P}} \\left[ L_p(x_p),\\, U_p(x_p) \\right]"} />
        </details>

        <details className="adv-details">
          <summary>2. Electricity Use</summary>
          <MathBlock tex={"E_{IT} = C_{IT} \\cdot \\lambda \\cdot H, \\qquad E_{\\text{facility}} = E_{IT} \\cdot \\text{PUE}"} />
          <MathBlock tex={"P_{\\text{facility}} = C_{IT}\\left(\\alpha + \\beta \\lambda\\right), \\qquad \\text{PUE}(\\lambda) = \\beta + \\frac{\\alpha}{\\lambda}"} />
        </details>

        <details className="adv-details">
          <summary>3. Cooling Efficiency (PUE) by Local Weather</summary>
          <p className="muted-meta">Uses local temperature, humidity, and air pressure. Efficiency is left blank when IT power is zero.</p>
          <MathBlock tex={"\\text{PUE}(t) = 1 + \\alpha_{\\text{elec}}(\\lambda_t) + \\alpha_{\\text{cool}}(T_{\\text{db}},\\, f_{\\text{evap}})"} />
        </details>

        <details className="adv-details">
          <summary>4. On-Site Cooling Water</summary>
          <p className="muted-meta">Tracks water evaporated, blown down, and discharged. Zero Liquid Discharge (ZLD) turns waste discharge into evaporation rather than removing water use.</p>
          <MathBlock tex={"W_{\\text{evap}} = \\frac{Q_{\\text{rej}} \\cdot f_{\\text{evap}} \\cdot 3600}{h_{fg}(T_{\\text{wb}})}, \\qquad W_{\\text{blowdown}} = \\frac{W_{\\text{evap}}}{\\text{CoC} - 1} - W_{\\text{drift}}"} />
          <MathBlock tex={"W_{\\text{fresh}} + W_{\\text{ext}} = W_{\\text{evap}} + W_{\\text{drift}} + W_{\\text{hum}} + W_{\\text{dom,cons}} + W_{\\text{ZLD}} + W_{\\text{disch}} + \\Delta S"} />
        </details>

        <details className="adv-details">
          <summary>5. Water Used to Generate Electricity</summary>
          <MathBlock tex={"W_{\\text{indirect}} = \\frac{E_{\\text{facility}}}{1 - \\ell_{\\text{T\\&D}}} \\cdot \\text{WCF}_{\\text{grid}}"} />
        </details>

        <details className="adv-details">
          <summary>6. Electricity Carbon Emissions</summary>
          <p className="muted-meta">Uses official Indian mainland grid emission factors (0.675 weighted average, 0.963 operating margin, 0.446 build margin tCO₂/MWh). Isolated islands are excluded.</p>
          <MathBlock tex={"\\text{CO}_2 = E_{\\text{grid}} \\cdot \\text{EF}_{\\text{grid}}"} />
        </details>

        <details className="adv-details">
          <summary>7. Groundwater Context &amp; Future Demand</summary>
          <p className="muted-meta">Shows local district groundwater stress for context only, and keeps planned future projects separate from data centers running today.</p>
          <MathBlock tex={"\\Delta \\text{Stage}(\\%) = 100 \\cdot \\frac{W_{\\text{hyp,GW}}}{R_{\\text{extractable,district}}}"} />
        </details>
      </div>
    </div>
  );
}
