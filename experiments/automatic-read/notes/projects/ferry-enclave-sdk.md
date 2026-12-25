# Ferry Enclave SDK
Go library for running services in AWS Nitro and GCP confidential VMs behind one interface.
## Attestation
Nitro attestation documents are COSE signed CBOR. Verify the certificate chain up to the AWS root, then compare PCR0 to PCR2 with the expected build measurements.
## Networking
Enclaves have no network card. All traffic goes over vsock through a proxy on the parent instance, so outbound TLS needs the proxy allow list.
## Time
Enclave clocks drift after the parent is suspended. Use an authenticated time source such as NTS, not the parent's clock.
