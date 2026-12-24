package com.fintech.sre.clearing.service;

import com.fintech.sre.clearing.dto.ClearingTransactionItem;
import com.fintech.sre.clearing.dto.SubmitIso20022Request;
import org.springframework.stereotype.Component;

import java.math.RoundingMode;
import java.time.Instant;

/**
 * Generates ISO 20022 pacs.008.001.08 XML payloads with escaped fields.
 */
@Component
public class Iso20022XmlBuilder {

    public String buildPacs008(String messageId, SubmitIso20022Request request, Instant now) {
        StringBuilder xml = new StringBuilder();
        xml.append("<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n");
        xml.append("<Document xmlns=\"urn:iso:std:iso:20022:tech:xsd:pacs.008.001.08\">\n");
        xml.append("  <FIToFICstmrCdtTrf>\n");
        xml.append("    <GrpHdr>\n");
        xml.append("      <MsgId>").append(escapeXml(messageId)).append("</MsgId>\n");
        xml.append("      <CreDtTm>").append(now.toString()).append("</CreDtTm>\n");
        xml.append("      <NbOfTxs>").append(request.transactions().size()).append("</NbOfTxs>\n");
        xml.append("      <CtrlSum>").append(request.declaredControlSum().setScale(2, RoundingMode.UNNECESSARY)).append("</CtrlSum>\n");
        xml.append("    </GrpHdr>\n");

        for (ClearingTransactionItem item : request.transactions()) {
            xml.append("    <CdtTrfTxInf>\n");
            xml.append("      <PmtId><EndToEndId>").append(escapeXml(item.endToEndId())).append("</EndToEndId></PmtId>\n");
            xml.append("      <IntrBkSttlmAmt Ccy=\"").append(escapeXml(request.currency())).append("\">")
                    .append(item.amount().setScale(2, RoundingMode.UNNECESSARY)).append("</IntrBkSttlmAmt>\n");
            if (request.debtorName() != null && !request.debtorName().isBlank()) {
                xml.append("      <Dbtr><Nm>").append(escapeXml(request.debtorName())).append("</Nm></Dbtr>\n");
            }
            if (request.debtorIban() != null && !request.debtorIban().isBlank()) {
                xml.append("      <DbtrAcct><Id><IBAN>").append(escapeXml(request.debtorIban())).append("</IBAN></Id></DbtrAcct>\n");
            }
            xml.append("      <CdtrAcct><Id><IBAN>").append(escapeXml(item.creditorIban())).append("</IBAN></Id></CdtrAcct>\n");
            xml.append("    </CdtTrfTxInf>\n");
        }

        xml.append("  </FIToFICstmrCdtTrf>\n");
        xml.append("</Document>");
        return xml.toString();
    }

    private String escapeXml(String value) {
        if (value == null) {
            return "";
        }
        return value.replace("&", "&amp;")
                .replace("<", "&lt;")
                .replace(">", "&gt;")
                .replace("\"", "&quot;")
                .replace("'", "&apos;");
    }
}
