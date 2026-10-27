import React, { useState } from "react";
import { api, ApiError } from "../shared/api";
import { al, refreshAll } from "../shared/hooks";
import { DietMark, Icon } from "../shared/icons";
import { Link } from "../shared/router";
import { Img, Stepper, useToast } from "../shared/ui";

export function useCartSet() {
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const set = async (id: string, qty: number, name?: string) => {
    setBusy(true);
    try {
      await api.post("/api/cart/set", { product_id: id, qty });
      refreshAll();
    } catch (e) {
      toast((e as ApiError).message, "error");
      refreshAll();
    } finally {
      setBusy(false);
    }
  };
  return { set, busy };
}

export function Timer({ text }: { text: string }) {
  return (
    <span className="timer">
      <Icon name="clock" size={10} /> {text}
    </span>
  );
}

export function ProductCard({ p, compact = false }: { p: any; compact?: boolean }) {
  const { set, busy } = useCartSet();
  return (
    <div className={`pcard ${compact ? "pcard-c" : ""} ${p.in_stock ? "" : "oos"}`}>
      <Link to={`/prn/${p.id}`} className="pcard-link" aria-label={`${p.name} ${p.size}, ${p.price_label}${p.mrp_label ? `, MRP ${p.mrp_label}` : ""}`}>
        <div className="pcard-img-wrap">
          <Img src={p.image} alt="" className="pcard-img" />
          {p.discount > 0 && (
            <span className="ribbon">
              {p.discount}%<br />
              OFF
            </span>
          )}
          {!p.in_stock && <span className="oos-tag">Out of Stock</span>}
        </div>
        <Timer text={p.eta} />
        <div className="pcard-name">{p.name}</div>
        <div className="pcard-size">{p.size}</div>
      </Link>
      <div className="pcard-foot">
        <div className="pcard-price">
          <b>{p.price_label}</b>
          {p.mrp_label && (
            <del>
              <span className="sr">MRP </span>
              {p.mrp_label}
            </del>
          )}
        </div>
        {!p.in_stock ? (
          <button type="button" className="gadd off" disabled {...al(`${p.name} is out of stock`)}>
            Notify
          </button>
        ) : p.qty > 0 ? (
          <Stepper qty={p.qty} name={p.name} busy={busy} onChange={(q) => set(p.id, q)} className="gstep" />
        ) : (
          <button type="button" className="gadd" disabled={busy} onClick={() => set(p.id, 1, p.name)} {...al(`Add ${p.name} ${p.size} to cart`)}>
            ADD
          </button>
        )}
      </div>
      {p.stock_note && p.in_stock && <div className="lowstock">{p.stock_note}</div>}
    </div>
  );
}

export function DietDot({ diet }: { diet: string }) {
  return <DietMark diet={diet} size={14} />;
}
