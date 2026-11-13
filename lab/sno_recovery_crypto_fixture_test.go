package recoveryfixture

// Offline fixtures for the proposed recovery envelope. These do not contact a
// cluster, approve a CSR, or establish admission/signing behavior on OpenShift.

import (
	"crypto"
	"crypto/rand"
	"crypto/rsa"
	"crypto/sha256"
	"crypto/tls"
	"crypto/x509"
	"crypto/x509/pkix"
	"encoding/pem"
	"math/big"
	"net"
	"os"
	"path/filepath"
	"testing"
	"time"
)

func key(t *testing.T) *rsa.PrivateKey {
	t.Helper()
	k, err := rsa.GenerateKey(rand.Reader, 2048)
	if err != nil {
		t.Fatal(err)
	}
	return k
}

func csr(t *testing.T, k *rsa.PrivateKey, serving bool) *x509.CertificateRequest {
	t.Helper()
	c := &x509.CertificateRequest{Subject: pkix.Name{CommonName: "system:node:master-0", Organization: []string{"system:nodes"}}}
	if serving {
		c.DNSNames = []string{"master-0"}
		c.IPAddresses = []net.IP{net.ParseIP("192.0.2.10")}
	}
	der, err := x509.CreateCertificateRequest(rand.Reader, c, k)
	if err != nil {
		t.Fatal(err)
	}
	parsed, err := x509.ParseCertificateRequest(der)
	if err != nil {
		t.Fatal(err)
	}
	if err := parsed.CheckSignature(); err != nil {
		t.Fatal(err)
	}
	return parsed
}

func TestNonceProofBindsExactKeyAndEnvelope(t *testing.T) {
	client, server := key(t), key(t)
	request := csr(t, client, false)
	if len(request.DNSNames) != 0 || len(request.IPAddresses) != 0 {
		t.Fatal("client SANs")
	}
	spki, err := x509.MarshalPKIXPublicKey(&client.PublicKey)
	if err != nil {
		t.Fatal(err)
	}
	if sha256.Sum256(spki) != sha256.Sum256(request.RawSubjectPublicKeyInfo) {
		t.Fatal("SPKI mismatch")
	}
	nonce := make([]byte, 32)
	if _, err := rand.Read(nonce); err != nil {
		t.Fatal(err)
	}
	message := append([]byte("fixture-run|cluster-id|node-uid|master-0|client|csr-digest|"), nonce...)
	digest := sha256.Sum256(message)
	signature, err := rsa.SignPKCS1v15(rand.Reader, client, crypto.SHA256, digest[:])
	if err != nil {
		t.Fatal(err)
	}
	public := request.PublicKey.(*rsa.PublicKey)
	if err := rsa.VerifyPKCS1v15(public, crypto.SHA256, digest[:], signature); err != nil {
		t.Fatal(err)
	}
	if err := rsa.VerifyPKCS1v15(&server.PublicKey, crypto.SHA256, digest[:], signature); err == nil {
		t.Fatal("cross-role key accepted")
	}
	changed := sha256.Sum256(append(append([]byte{}, message...), []byte("different-role-or-nonce")...))
	if err := rsa.VerifyPKCS1v15(public, crypto.SHA256, changed[:], signature); err == nil {
		t.Fatal("replayed proof accepted")
	}
}

func issued(t *testing.T, ca *x509.Certificate, caKey *rsa.PrivateKey, k *rsa.PrivateKey, serving bool) []byte {
	t.Helper()
	r := csr(t, k, serving)
	now := time.Now()
	c := &x509.Certificate{SerialNumber: big.NewInt(now.UnixNano()), Subject: r.Subject,
		NotBefore: now.Add(-time.Minute), NotAfter: now.Add(time.Hour),
		KeyUsage: x509.KeyUsageDigitalSignature | x509.KeyUsageKeyEncipherment,
		DNSNames: r.DNSNames, IPAddresses: r.IPAddresses}
	if serving {
		c.ExtKeyUsage = []x509.ExtKeyUsage{x509.ExtKeyUsageServerAuth}
	} else {
		c.ExtKeyUsage = []x509.ExtKeyUsage{x509.ExtKeyUsageClientAuth}
	}
	der, err := x509.CreateCertificate(rand.Reader, c, ca, &k.PublicKey, caKey)
	if err != nil {
		t.Fatal(err)
	}
	return der
}

func combined(der []byte, k *rsa.PrivateKey) []byte {
	data := pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: der})
	return append(data, pem.EncodeToMemory(&pem.Block{Type: "RSA PRIVATE KEY", Bytes: x509.MarshalPKCS1PrivateKey(k)})...)
}

func TestCombinedStoresAndIndependentServingVerification(t *testing.T) {
	caKey := key(t)
	now := time.Now()
	ca := &x509.Certificate{SerialNumber: big.NewInt(1), Subject: pkix.Name{CommonName: "disposable-fixture-ca"},
		NotBefore: now.Add(-time.Hour), NotAfter: now.Add(2 * time.Hour), IsCA: true, BasicConstraintsValid: true,
		KeyUsage: x509.KeyUsageCertSign}
	caDER, err := x509.CreateCertificate(rand.Reader, ca, ca, &caKey.PublicKey, caKey)
	if err != nil {
		t.Fatal(err)
	}
	ca, err = x509.ParseCertificate(caDER)
	if err != nil {
		t.Fatal(err)
	}
	roots := x509.NewCertPool()
	roots.AddCert(ca)
	dir := t.TempDir()
	client, server := key(t), key(t)
	for _, role := range []struct {
		name    string
		k       *rsa.PrivateKey
		serving bool
	}{
		{"kubelet-client", client, false}, {"kubelet-server", server, true},
	} {
		der := issued(t, ca, caKey, role.k, role.serving)
		path := filepath.Join(dir, role.name+"-recovery-fixture.pem")
		if err := os.WriteFile(path, combined(der, role.k), 0600); err != nil {
			t.Fatal(err)
		}
		current := filepath.Join(dir, role.name+"-current.pem")
		tmp := current + ".fixture"
		if err := os.Symlink(path, tmp); err != nil {
			t.Fatal(err)
		}
		if err := os.Rename(tmp, current); err != nil {
			t.Fatal(err)
		}
		pair, err := tls.LoadX509KeyPair(current, current)
		if err != nil {
			t.Fatal(err)
		}
		leaf, err := x509.ParseCertificate(pair.Certificate[0])
		if err != nil {
			t.Fatal(err)
		}
		usage := x509.ExtKeyUsageClientAuth
		if role.serving {
			usage = x509.ExtKeyUsageServerAuth
		}
		if _, err := leaf.Verify(x509.VerifyOptions{Roots: roots, KeyUsages: []x509.ExtKeyUsage{usage}}); err != nil {
			t.Fatal(err)
		}
		if role.serving {
			for _, host := range []string{"master-0", "192.0.2.10"} {
				if err := leaf.VerifyHostname(host); err != nil {
					t.Fatal(err)
				}
			}
			if err := leaf.VerifyHostname("192.0.2.11"); err == nil {
				t.Fatal("unexpected SAN accepted")
			}
		}
		info, err := os.Stat(path)
		if err != nil || info.Mode().Perm() != 0600 {
			t.Fatal("unsafe store permissions")
		}
		wrong := key(t)
		if _, err := tls.X509KeyPair(combined(der, wrong), combined(der, wrong)); err == nil {
			t.Fatal("mismatched issued key accepted")
		}
	}
}

func TestSecondReplacementFailureRestoresBothPriorLinks(t *testing.T) {
	dir := t.TempDir()
	for _, role := range []string{"client", "server"} {
		old := filepath.Join(dir, role+"-old")
		if err := os.WriteFile(old, []byte("old target preserved"), 0600); err != nil {
			t.Fatal(err)
		}
		if err := os.Symlink(old, filepath.Join(dir, role+"-current")); err != nil {
			t.Fatal(err)
		}
	}
	client := filepath.Join(dir, "client-current")
	old, err := os.Readlink(client)
	if err != nil {
		t.Fatal(err)
	}
	newPath := filepath.Join(dir, "client-new")
	if err := os.WriteFile(newPath, []byte("new fixture"), 0600); err != nil {
		t.Fatal(err)
	}
	tmp := client + ".fixture"
	if err := os.Symlink(newPath, tmp); err != nil {
		t.Fatal(err)
	}
	if err := os.Rename(tmp, client); err != nil {
		t.Fatal(err)
	}
	// A missing second temp link makes replacement fail before any server change.
	if err := os.Rename(filepath.Join(dir, "missing-temp"), filepath.Join(dir, "server-current")); err == nil {
		t.Fatal("failure not exercised")
	}
	if err := os.Symlink(old, tmp); err != nil {
		t.Fatal(err)
	}
	if err := os.Rename(tmp, client); err != nil {
		t.Fatal(err)
	}
	for _, role := range []string{"client", "server"} {
		got, err := os.Readlink(filepath.Join(dir, role+"-current"))
		if err != nil || got != filepath.Join(dir, role+"-old") {
			t.Fatalf("%s prior state not restored", role)
		}
	}
}
