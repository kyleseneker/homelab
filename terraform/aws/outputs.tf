output "kms_key_id" {
  description = "KMS key ID"
  value       = aws_kms_key.vault_unseal.key_id
}

output "kms_key_arn" {
  description = "KMS key ARN"
  value       = aws_kms_key.vault_unseal.arn
}

output "kms_key_alias" {
  description = "KMS key alias"
  value       = aws_kms_alias.vault_unseal.name
}

output "iam_user_name" {
  description = "IAM user name"
  value       = aws_iam_user.vault_unseal.name
}

output "aws_access_key_id" {
  description = "AWS access key ID for the vault-unseal IAM user"
  value       = aws_iam_access_key.vault_unseal.id
}

output "aws_secret_access_key" {
  description = "AWS secret access key for the vault-unseal IAM user"
  value       = aws_iam_access_key.vault_unseal.secret
  sensitive   = true
}

output "etcd_encryption_key_arn" {
  description = "KMS key ARN for Kubernetes Secret encryption"
  value       = aws_kms_key.etcd_encryption.arn
}

output "etcd_encryption_access_key_id" {
  description = "AWS access key ID for the etcd-encryption IAM user"
  value       = aws_iam_access_key.etcd_encryption.id
}

output "etcd_encryption_secret_access_key" {
  description = "AWS secret access key for the etcd-encryption IAM user"
  value       = aws_iam_access_key.etcd_encryption.secret
  sensitive   = true
}

output "velero_offsite_bucket_name" {
  description = "S3 bucket name for Velero offsite backups"
  value       = aws_s3_bucket.velero_offsite.id
}

output "velero_offsite_bucket_arn" {
  description = "S3 bucket ARN for Velero offsite backups"
  value       = aws_s3_bucket.velero_offsite.arn
}

output "velero_offsite_access_key_id" {
  description = "AWS access key ID for the velero-offsite IAM user"
  value       = aws_iam_access_key.velero_offsite.id
}

output "velero_offsite_secret_access_key" {
  description = "AWS secret access key for the velero-offsite IAM user"
  value       = aws_iam_access_key.velero_offsite.secret
  sensitive   = true
}

output "household_zone_id" {
  description = "Route 53 hosted zone ID for the household domain"
  value       = aws_route53_zone.household.zone_id
}

output "household_name_servers" {
  description = "Name servers for the household domain"
  value       = aws_route53_zone.household.name_servers
}

output "cert_manager_dns01_access_key_id" {
  description = "AWS access key ID for the cert-manager-dns01 IAM user"
  value       = aws_iam_access_key.cert_manager_dns01.id
}

output "cert_manager_dns01_secret_access_key" {
  description = "AWS secret access key for the cert-manager-dns01 IAM user"
  value       = aws_iam_access_key.cert_manager_dns01.secret
  sensitive   = true
}

output "proxmox_acme_dns01_access_key_id" {
  description = "AWS access key ID for the proxmox-acme-dns01 IAM user"
  value       = aws_iam_access_key.proxmox_acme_dns01.id
}

output "proxmox_acme_dns01_secret_access_key" {
  description = "AWS secret access key for the proxmox-acme-dns01 IAM user"
  value       = aws_iam_access_key.proxmox_acme_dns01.secret
  sensitive   = true
}

output "restore_test_access_key_id" {
  description = "Access key ID for the read-only restore test user"
  value       = aws_iam_access_key.restore_test.id
}

output "restore_test_secret_access_key" {
  description = "Secret access key for the read-only restore test user"
  value       = aws_iam_access_key.restore_test.secret
  sensitive   = true
}

output "drill_reader_access_key_id" {
  description = "Access key ID for the read-only recovery drill user"
  value       = aws_iam_access_key.drill_reader.id
}

output "drill_reader_secret_access_key" {
  description = "Secret access key for the read-only recovery drill user"
  value       = aws_iam_access_key.drill_reader.secret
  sensitive   = true
}
